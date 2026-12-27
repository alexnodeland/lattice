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
    And they rename it
    Then the chat has its new name
    When alice renames it in a window of her own, while they have it open
    Then the chat has its new name

  Scenario: A chat is renamed from the list of chats, and someone with the list open sees the new name at once
    When they start a chat of their own
    And they open the workspace's chats
    And they rename it from the list of chats
    Then the list of chats has its new name
    When alice renames it from the list of chats in a window of her own, while they have the list open
    Then the list of chats has its new name

  Scenario: A new chat gets a name from a small model, live, in its page and in the list
    When they start a chat by writing "plan the quarterly review"
    Then the chat is named by itself

  Scenario: A chat a person named first keeps the name they gave it
    When they start a chat of their own
    And they post "name me: plan the quarterly review"
    Then the chat keeps the name they gave it
