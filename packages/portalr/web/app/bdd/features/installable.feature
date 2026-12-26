Feature: Installing the portal
  The portal is added to a phone's home screen or installed on a desktop from its manifest, which
  anyone is served before they sign in, and it opens without the browser's chrome.

  Scenario: A visitor's browser finds a manifest it can install the portal from
    When someone opens the portal's sign-in page
    Then the browser reads the portal's manifest without a complaint
    And the manifest opens the portal in a window of its own, with icons of 192 and 512 pixels
    And every icon the manifest names loads at the size it says
    And the browser finds nothing that stops it installing the portal
