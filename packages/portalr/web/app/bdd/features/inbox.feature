Feature: Inbox
  What waits for a person in the workspace is in one place: the chats whose agent asks them
  something, and the changes it proposes, wherever each was made.

  Background:
    Given bob has signed in
    And they open the workspace "notes"

  Scenario: A question waits in the Inbox, and is answered there
    When they start a chat of their own
    And they post "ask me something"
    And the agent asks "Which week?"
    And they open the workspace's inbox
    Then their chat waits there, and asks "Which week?"
    When they answer their chat there with "The next" and "Agenda"
    Then their chat doesn't wait there
    When they open the chat they started
    Then the assistant says "Done: The next; Agenda"

  Scenario: A chat that waits is a press away
    When they start a chat of their own
    And they post "ask me something"
    And the agent asks "Which week?"
    And they open the workspace's inbox
    And they open their chat from there
    Then the agent asks "Which week?"

  Scenario: Rejecting a proposal from the Inbox
    When they start the chat "Elsewhere"
    And they post "propose an edit"
    And they keep the note the assistant proposed an edit to
    And they open the workspace's inbox
    Then the note's proposal is open there
    When they reject the note's proposal there
    Then the note's proposal is "Rejected" there

  Scenario: A link kept from when the proposals had a page of their own
    When they go to the address the proposals had
    Then they see the page "Inbox"
