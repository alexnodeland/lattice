Feature: The workspace's places
  The places of a workspace are in a panel at the side of a wide window, which a person can fold
  away, and along the foot of a phone's.

  Background:
    Given bob has signed in
    And they open the workspace "notes"

  Scenario: The panel folded away stays folded
    When they fold the panel away
    Then the panel is folded, with a new chat still at hand
    When they reload the page
    Then the panel is folded, with a new chat still at hand
    When they show the panel
    Then they see the workspace's places

  @phone
  Scenario: On a phone, a chat has the window to itself
    Then the places are along the window's foot
    When they start a chat of their own by writing to the agent
    Then their chat opens, and the assistant answers it
    And the chat has the window to itself, with its way back at the top
