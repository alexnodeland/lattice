Feature: Every chat
  A person finds a chat again: in the panel, by its title in the search, or among those that need
  them.

  Background:
    Given bob has signed in
    And they open the workspace "notes"

  Scenario: A chat that waits is among those that need them, until it is answered
    When they start a chat of their own
    And they post "ask me something"
    And the agent asks "Which week?"
    And they open the workspace's chats
    And they show the chats that need them
    Then their chat is listed as "Waiting for you"
    When they reload the page
    Then their chat is listed as "Waiting for you"
    When they pick their chat in the panel
    And they choose "The next"
    And they choose "Agenda"
    And they answer
    Then the assistant says "Done: The next; Agenda"
    When they open the workspace's chats
    And they show the chats that need them
    Then their chat isn't among them

  Scenario: A chat is found by its title, from anywhere in the workspace
    When they start a chat of their own
    And they open the workspace's files
    And they search for their chat, and go to it
    Then their chat is open

  Scenario: A chat is renamed from its menu, and someone with it open sees the new name at once
    When they start a chat of their own
    And they rename it to "Moving the photo library"
    Then the chat is named "Moving the photo library"
    When alice renames it to "Moving the photo library, then the music" in a window of her own, while they have it open
    Then the chat is named "Moving the photo library, then the music"
