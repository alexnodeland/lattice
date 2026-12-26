Feature: Automations
  A person sees the workspace's automations and the schedules that tick into it, and a workspace's admin
  installs, edits and archives stored automations as reflexr's JSON.

  Scenario: An editor sees the automations and schedules, and changes none
    Given bob has signed in
    And they open the workspace "notes"
    When they open the workspace's automations
    Then the automation "portalr:triage" is listed "in code"
    And the schedule "portalr:digest" is listed
    And they can't install an automation
    When they open the automation "portalr:triage"
    Then they see "In the application's code, the same in every workspace."
    And they can't edit or archive it

  Scenario: The automations and their runs are a press apart
    Given bob has signed in
    And they open the workspace "notes"
    When they open the workspace's automations
    Then the automation "portalr:triage" is listed "A ticket was opened: triage it."
    When they switch to "Runs"
    Then the page is "Runs"
    When they switch to "Automations"
    Then the page is "Automations"

  Scenario: An admin installs a stored automation, edits it, and archives it
    Given alice has signed in
    And they open the workspace "notes"
    When they open the workspace's automations
    And they install an automation of their own
    Then their automation is listed "stored, version 1"
    When they open their automation
    And they describe their automation as "Triage it twice"
    Then they see "Stored in this workspace, version 2."
    When they change only its description, in the JSON shown, to "Triage it thrice"
    Then they see "Stored in this workspace, version 3."
    When they archive their automation
    Then their automation isn't listed
    When they open their automation's page again
    Then they see "Automation not found"

  Scenario: An automation reflexr refuses says why on its field
    Given alice has signed in
    And they open the workspace "notes"
    When they open the workspace's automations
    And they install "not json"
    Then the field says "That isn't JSON"
    When they install an automation with no throttle
    Then the field says "The automation wasn't installed: what was asked for isn't valid: rule.when.throttle."
    When they install an automation whose throttle allows "ten"
    Then the field says "rule.when.throttle.at_most"

  Scenario: An edit over someone else's is refused
    Given alice has signed in
    And they open the workspace "notes"
    When they open the workspace's automations
    And they install an automation of their own
    And they open their automation
    And the automation is changed elsewhere to "Triage it elsewhere"
    And they describe their automation as "Triage it here"
    Then the field says "The automation wasn't saved: that can't be done as things stand."
    And they see "Stored in this workspace, version 2."
    And they see "Version 2 was saved since you opened this."
    When they load version 2
    And they describe their automation as "Triage it here"
    Then they see "Stored in this workspace, version 3."
