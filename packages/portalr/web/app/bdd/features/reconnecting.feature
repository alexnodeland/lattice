Feature: A stream that is closed and asks again
  The server asks again who may read a workspace, and closes a stream that may not. When what it
  closed was only a token that ended, or a store that was down for a moment, a person never
  notices: what they were writing is still there, and nothing is said or shown twice.

  Scenario: A token that ended is renewed without the person noticing
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And they write half a sentence in the message box
    And the workspace's stream is closed with 4401
    Then the stream comes back, after one renewal of the token
    And the half sentence is still in the message box
    And the page says nothing of the connection
    When they post "after the cut"
    Then the chat still has their message "after the cut" once, after a wait
    And the assistant says "You said: after the cut"

  Scenario: A stream cut while an answer is coming goes on with it
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And the workspace's stream will be closed with 4401 after the first part of an answer
    And they post "tell me more"
    Then the stream was cut while the answer was coming
    And the stream comes back, after one renewal of the token
    And the assistant says "You said: tell me more"
    And the answer "You said: tell me more" is there once, whole
    And the chat still has their message "tell me more" once, after a wait
    And the page says nothing of the connection

  Scenario: A store that was down for a moment is not noticed either
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And they write half a sentence in the message box
    And the workspace's stream is closed with 1013
    Then the stream comes back, with no renewal of the token
    And the half sentence is still in the message box
    And the page says nothing of the connection

  Scenario: A token that can't be renewed ends in being signed out
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And the token can no longer be renewed
    And the workspace's stream is closed with 4401
    Then the page is signed out

  Scenario: A person who may no longer read is told so in plain words
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And the chat's stream is closed with 4403
    Then the page says "You don't have access to this workspace."
    And there is a button to check again

  Scenario: A server that keeps refusing the token is asked for a new one once, not in a loop
    Given the workspace's streams can be cut
    And bob has signed in
    And they open the workspace "notes"
    When they start a chat of their own
    And the chat's stream is closed with 4401
    And the stream comes back, after one renewal of the token
    And the chat's stream is closed again with 4401
    Then the page says "The connection to this workspace ended."
    And the token was renewed once in all
    And there is a button to connect now
