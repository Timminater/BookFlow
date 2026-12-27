# Reader upgrade and offline reading

## Before upgrading

1. Reconnect each browser or installed BookFlow app that has been used offline.
   Open the app with its original account, wait for the pending reading positions
   to sync, then check the position on the book page. Do this before logging out.
2. Upgrade the server. Reopen BookFlow online once in each browser and accept the
   app update. Wait for the offline badges before travelling.
3. For an acceptance check, turn off the network and reload the app. Open a
   saved EPUB, search for a word, select a result and choose **Return to my place**.
   Reconnect and verify that the reading position stayed put.

The previous offline database used names and shared one namespace across apps
on the same origin. Old browser locators had no owner. BookFlow now scopes
offline storage to the installation path and the account ID and associates
positions with a file. It leaves the old records untouched and starts a fresh
cache. Unsynced positions in an old browser cache will therefore not appear in
the upgraded app. No server library reimport or Kobo reset is necessary.

## Daily use

- Use HTTPS and allow browser storage. The app caches the three most recently
  read supported titles, subject to available space. It can substitute an older
  title if one is unavailable. An open file stays protected during refresh.
  Temporary outages preserve cached copies. Revoked access is handled separately.
- Reading actions are stored locally and retried on reconnection. Scrolling
  back deliberately counts as a new position. Avoid signing out before sync
  finishes. Sign-out clears cached book files and queued changes for that account.
- **Reading history** in the reader offers up to five earlier saved locations
  for the open file. It shows the source and time of the last server update.
  History accumulates after upgrading. Restoring a confirmed location is a new
  reading action. A replacement edition can resume by percentage, with no
  automatic transfer of sentence anchors from a different file.
- **Search book** works in open EPUB and KEPUB files, including offline copies.
  It runs locally and shows up to 250 results per search. Choose a result to
  preview it. **Return to my place** leaves the saved position intact.
  **Continue here** makes the displayed page the new reading position.
  Closing the search stops the remaining chapters. Image-only pages have no
  searchable text.
