Feature: Searching a chat
  A person searches everything said in a chat from the menu its title opens, summaries' older
  parts included, and goes to what they find; what only a file someone may not see was named in
  is never found by them (portalr ADR-0120).

  Scenario: Finding what was said before a compaction, and going to it
    Given bob has signed in
    And they open the workspace "notes"
    When they start the chat "Found"
    And they post "😀 The invoice total is 4,200 euros"
    Then the assistant says "You said: 😀 The invoice total is 4,200 euros"
    When they post "hello"
    Then the assistant says "You said: hello"
    When they post "hello again"
    Then the assistant says "You said: hello again"
    When they enter "/compact"
    And they search the chat for "invoice"
    Then the search finds "😀 The invoice total is 4,200 euros" said by "You"
    And the search marks "invoice" in "😀 The invoice total is 4,200 euros" said by "You"
    When they go to "😀 The invoice total is 4,200 euros" said by "You"
    Then the chat shows "😀 The invoice total is 4,200 euros" said by "You", marked
    When they go back to the search
    Then the search has "invoice" and finds "😀 The invoice total is 4,200 euros" said by "You"

  Scenario: Finding that nothing was said, and that every word has to be there
    Given bob has signed in
    And they open the workspace "notes"
    When they start the chat "Empty"
    And they post "The invoice total is 4,200 euros"
    Then the assistant says "You said: The invoice total is 4,200 euros"
    When they search the chat for "invoice zebra"
    Then the search says that nothing was found for "invoice zebra"
    When they search for "invoic"
    Then the search finds "The invoice total is 4,200 euros" said by "You"

  @phone
  Scenario: On a phone, a sheet, and the chat at what was found
    Given bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own by writing to the agent
    And their chat opens, and the assistant answers it
    And they post "The invoice total is 4,200 euros"
    Then the assistant says "You said: The invoice total is 4,200 euros"
    When they search the chat for "invoice"
    Then the search finds "The invoice total is 4,200 euros" said by "You"
    When they go to "The invoice total is 4,200 euros" said by "You"
    Then the chat shows "The invoice total is 4,200 euros" said by "You", marked
    When they go back to the search
    Then the search has "invoice" and finds "The invoice total is 4,200 euros" said by "You"

  Scenario: Not finding what only a file they may not see was named in
    Given alice has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And they post "propose an edit"
    And they keep the note the assistant proposed an edit to
    And they search the chat for "version"
    Then the search finds a result of a tool
    When they close the search
    And they restrict the note, so that only alice may see it
    And they sign out
    And bob has signed in
    And they open the workspace "notes"
    And they open the chat alice started by its address
    And they search the chat for "version"
    Then the search says that nothing was found for "version"
