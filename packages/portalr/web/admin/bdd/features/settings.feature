Feature: Settings
  A tenant's owners and admins lower a connected app's hourly limit for the tenant, never above
  the operator's, or the default, and set it back. A scenario sets
  back what it changed, so it can run again on the same application.

  Scenario: A tenant's limit lowered, a raise refused naming its ceiling, and back
    Given alice has signed in to admin
    When they open Settings for the tenant
    Then the line of "FreeCAD's tries an hour" says 30
    When they open "FreeCAD's tries an hour"
    And they lower "FreeCAD's tries an hour" to 12
    Then 12 applies to "FreeCAD's tries an hour", set here
    And the line of "FreeCAD's tries an hour" says 12
    When they try to raise "FreeCAD's tries an hour" to 1000
    Then they are told it may be at most 30, the default
    When they set "FreeCAD's tries an hour" back to the default
    Then 30 applies to "FreeCAD's tries an hour"

  Scenario: A tenant's tools narrowed, and back
    Given alice has signed in to admin
    When they open Settings for the tenant
    And they open "Blender's tools"
    And they uncheck "look (reads)" in "Blender's tools" and save
    Then "look (reads)" is unchecked in "Blender's tools"
    When they set "Blender's tools" back to the default
    Then "look (reads)" is checked in "Blender's tools"

  Scenario: A tenant turns a chat's own compaction off, told in words, and back
    Given alice has signed in to admin
    When they open Settings for the tenant
    And they open "Compact a long chat by itself"
    Then "Compact a long chat by itself" is on, in words
    When they choose "Off" for "Compact a long chat by itself" and save
    Then "Compact a long chat by itself" is off, in words, set here
    When they set "Compact a long chat by itself" back to the default
    Then "Compact a long chat by itself" is on, in words
