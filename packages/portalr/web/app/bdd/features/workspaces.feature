Feature: Workspaces
  A person opens the workspaces grantr lets them open, in the tenant they chose.

  Background:
    Given bob has signed in

  Scenario: Opening a workspace
    When they open the workspace "notes"
    Then they are in the workspace "notes"
    When they go back to every workspace in "acme"
    Then they see the workspaces "notes" and "plans"

  Scenario: Going from one workspace to another
    When they open the workspace "notes"
    And they go to the workspace "plans" by the switcher
    Then they are in the workspace "plans"
