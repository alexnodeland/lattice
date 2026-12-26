Feature: Home
  A workspace opens on Home, where a person starts a chat by writing to the agent.

  Background:
    Given bob has signed in
    And they open the workspace "notes"

  Scenario: Starting a chat by writing to the agent
    Then they see the page "What should we work on?"
    When they start a chat of their own by writing to the agent
    Then their chat opens, and the assistant answers it
