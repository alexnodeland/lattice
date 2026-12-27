Feature: Chats
  A person chats with the workspace's agent in a chat: they see its answer as it streams,
  answer what it asks, approve what it would do, accept or reject what it proposes, and see why
  a turn failed, and try it again, or that it reached its limit, and go on.

  Background:
    Given bob has signed in
    And they open the workspace "notes"

  Scenario: Starting a chat, and the agent's answer
    When they start the chat "Hello"
    And they post "hello"
    Then the assistant says "You said: hello"

  Scenario: Answering the agent's questions by choosing
    When they start the chat "Question"
    And they post "ask me something"
    Then the agent asks "Which week?"
    When they choose "The next"
    And they choose "Agenda"
    And they choose "Actions"
    And they answer
    Then the assistant says "Done: The next; Agenda, Actions"
    And the agent's questions say "The next" was chosen

  Scenario: Answering a question in their own words
    When they start the chat "Own words"
    And they post "ask me something"
    And they choose "Other"
    And they write "After the launch"
    And they choose "Decisions"
    And they answer
    Then the assistant says "Done: After the launch; Decisions"

  Scenario: A turn that fails says so, and is tried again
    When they start the chat "Failing"
    And they post "fail"
    Then the chat says 1 turn failed
    When they try it again
    Then the chat says 2 turns failed

  Scenario: A turn that reaches its limit of requests says so, and the chat goes on
    When they start the chat "Limited"
    And they post "loop"
    Then the chat says its turn reached its limit of 8 requests to the model
    When they go on
    Then the assistant says "Going on from where it stopped."

  Scenario: Approving what the agent would do
    When they start the chat "Approval"
    And they post "publish the notes"
    Then the agent asks to run "publish"
    When they approve it
    Then the assistant says "Done: Published the notes"

  Scenario: Having the agent ask before it changes something
    When they start the chat "Asking first"
    And they have the agent ask before it changes something
    Then the message box says it asks first

  Scenario: Seeing how much a model can read
    When they start the chat "Models"
    Then the choice of model says of "Fast" "Small and quick. Reads up to 32,000 tokens."

  Scenario: Having a chat compacted earlier
    When they start the chat "Limits"
    And they have it compacted at 50 percent
    Then the chat's size says "Compacts by itself at 16,000, the mark."

  Scenario: Lowering what a chat may use with a command
    When they start the chat "Commands"
    And they enter "/autocompact 16k"
    Then the message box says "This chat may now use up to 16,000 tokens with this model."
    When they enter "/context"
    Then the chat's size says "Up to 16,000 tokens"

  Scenario: Choosing how a chat is compacted
    When they start the chat "Whole"
    And they have it compacted with "Nothing summarized"
    Then its limits say it is compacted with "Nothing summarized"
    When they have the newest 25 percent stay as it is
    Then its limits say that the newest 25 percent stays

  Scenario: Reading what the agent reads of a compacted chat
    When they start the chat "Compacted"
    And they post "Plan the launch for Tuesday"
    Then the assistant says "You said: Plan the launch for Tuesday"
    When they post "hello"
    Then the assistant says "You said: hello"
    When they post "hello again"
    Then the assistant says "You said: hello again"
    When they enter "/compact Keep the day"
    And they open what the agent reads of the older messages
    Then the summary has "Plan the launch for Tuesday" under "What people want"
    And it was made with the note "Keep the day"

  Scenario: Reading what people added to a chat's summary
    When they start the chat "Corrected"
    And they post "Plan the launch for Tuesday"
    Then the assistant says "You said: Plan the launch for Tuesday"
    When they post "hello"
    Then the assistant says "You said: hello"
    When they post "hello again"
    Then the assistant says "You said: hello again"
    When they enter "/compact"
    And they add "It moved to Wednesday" to its summary from elsewhere
    And they open what the agent reads of the older messages
    Then the summary has "It moved to Wednesday" under "Added by people"
    And the summary has "Plan the launch for Tuesday" under "What people want"

  Scenario: Correcting what the agent reads of a compacted chat, and undoing it
    When they start the chat "Undone"
    And they post "Plan the launch for Tuesday"
    Then the assistant says "You said: Plan the launch for Tuesday"
    When they post "hello"
    Then the assistant says "You said: hello"
    When they post "hello again"
    Then the assistant says "You said: hello again"
    When they enter "/compact"
    And they open what the agent reads of the older messages
    And they take out "Plan the launch for Tuesday" and add "It moved to Wednesday"
    Then the summary has "It moved to Wednesday" under "Added by people"
    And the summary has no "Plan the launch for Tuesday"
    When they undo the last change
    Then the summary has "Plan the launch for Tuesday" under "What people want"
    When they undo the compaction
    Then the chat says "Compaction undone here"

  Scenario: Sending a line that only looks like a command
    When they start the chat "Paths"
    And they enter "/etc/hosts is wrong"
    Then the chat has their message "/etc/hosts is wrong"

  Scenario: Accepting a proposal
    When they start the chat "Accepting"
    And they post "propose an edit"
    Then they see the proposal "Move the launch to Tuesday"
    When they accept it
    Then the proposal is "Accepted"
    And the note says "Launch on Tuesday."

  Scenario: Rejecting a proposal
    When they start the chat "Rejecting"
    And they post "propose an edit"
    Then they see the proposal "Move the launch to Tuesday"
    When they reject it
    Then the proposal is "Rejected"
    And the note says "Launch on Monday."

  Scenario: Thumbs on the agent's answer
    When they start the chat "Thumbs"
    And they post "hello"
    And they find the assistant's answer helpful
    Then the answer shows them finding it helpful

  Scenario: A message the chat has no room for
    When they start the chat "Full"
    And they post "hello"
    Then the assistant says "You said: hello"
    When they send more than the chat has room for
    Then the chat says it wasn't sent, and they still have their words
    When they take their words to a new chat
    Then the new chat has their words

  Scenario: A message whose outcome is unknown, after looking at another chat
    Given the server's first answer to a message is an error that names no command
    When they start the chat "Unsure"
    And they post "hello"
    Then they are told that it may not have been sent
    When they start the chat "Elsewhere"
    And they go back to the chat "Unsure"
    Then the chat has their message "hello", which may not have been sent
    When they press Send again on it
    Then the assistant says "You said: hello"
    And the chat has their message "hello" once

  Scenario: A message whose outcome is unknown is not handed to the next person who signs in
    Given the server's first answer to a message is an error that names no command
    When they start the chat "Handed"
    And they post "private words"
    Then they are told that it may not have been sent
    When they sign out
    And alice has signed in
    And they open the workspace "notes"
    And they open the chat "Handed"
    Then the chat shows nothing of the message "private words"
