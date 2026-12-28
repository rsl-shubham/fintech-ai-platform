# Commit Message Guidelines

Use these guidelines when writing a commit message for this repository.

## Why good commit messages matter?

A well-crafted Git commit message is the best way to communicate context about a change to fellow developers (and indeed to your future self). A diff will tell you _what_ changed, but only the commit message can properly tell you _why_.

Peter Hutterer makes this point well:

> “Re-establishing the context of a piece of code is wasteful. We can’t avoid it completely, so our efforts should go to reducing it as much as possible. Commit messages can do exactly that and as a result, a commit message shows whether a developer is a good collaborator.”

A well-cared for log is a beautiful and useful thing. `git blame`, `revert`, `rebase`, `log`, `shortlog` and other subcommands come to life. Reviewing others’ commits and pull requests becomes something worth doing, and suddenly can be done independently. Understanding why something happened months or years ago becomes not only possible but efficient.

A project’s long-term success rests (among other things) on its maintainability, and a maintainer has few tools more powerful than their project’s log.

## Guidelines

The following guidelines define conventions around:
1. **Style**. Markup syntax, wrap margins, grammar, capitalization, punctuation.
2. **Content**. What kind of information should the body of the commit message (if any) contain? What should it not contain?
3. **Metadata**. How should issue tracking IDs, pull request numbers, etc. be referenced?

### The rules of a great Git commit message

1. Separate subject from body with a blank line
2. Limit the subject line to 50 characters
3. Capitalize the subject line
4. Do not end the subject line with a period
5. Use the imperative mood in the subject line
6. Wrap the body at 72 characters
7. Use the body to explain _what_ and _why_ vs. _how_
8. Separate paragraphs with blank lines
9. Use bullet points / numbered lists when appropriate
10. Align wrapped text in lists properly
11. (Optional) Use titled sections to organize content
12. For complex bug fixes, use the "Issue, Cause, Fix" format

### 1. Separate subject from body with a blank line

From the git commit manpage:

> “Though not required, it’s a good idea to begin the commit message with a single short (less than 50 character) line summarizing the change, followed by a blank line and then a more thorough description. The text up to the first blank line in a commit message is treated as the commit title, and that title is used throughout Git. For example, git-format-patch(1) turns a commit into email, and it uses the title on the Subject line and the rest of the commit in the body.”

Firstly, not every commit requires both a subject and a body. Sometimes a single line is fine, especially when the change is so simple that no further context is necessary. For example:

```
Fix typo in introduction to user guide
```

Nothing more need be said; if the reader wonders what the typo was, they can simply take a look at the change itself, i.e. use `git show` or `git diff` or `git log -p`.

However, when a commit merits a bit of explanation and context, you need to write a body. For example:

```
Derezz the master control program

MCP turned out to be evil and had become intent on world domination.
This commit throws Tron's disc into MCP (causing its deresolution)
and turns it back into a chess game.
```

The separation of subject from body pays off when browsing the log. Here’s the full log entry:

```
$ git log
commit 42e769bdf4894310333942ffc5a15151222a87be
Author: Kevin Flynn <kevin@flynnsarcade.com>
Date:   Fri Jan 01 00:00:00 1982 -0200

 Derezz the master control program

 MCP turned out to be evil and had become intent on world domination.
 This commit throws Tron's disc into MCP (causing its deresolution)
 and turns it back into a chess game.
```

And now `git log --oneline`, which prints out just the subject line:

```
42e769 Derezz the master control program
```

Or, git shortlog, which groups commits by user, again showing just the subject line for concision:

```
$ git shortlog
Kevin Flynn (1):
      Derezz the master control program

Alan Bradley (1):
      Introduce security program "Tron"

Ed Dillinger (3):
      Rename chess program to "MCP"
      Modify chess program
      Upgrade chess program

Walter Gibbs (1):
      Introduce protoype chess program
```

There are a number of other contexts in Git where the distinction between subject line and body kicks in—but none of them work properly without the blank line in between.

### 2. Limit the subject line to 50 characters

50 characters is not a hard limit, just a rule of thumb. Keeping subject lines at this length ensures that they are readable, and forces the author to think for a moment about the most concise way to explain what’s going on.

GitHub’s UI is fully aware of these conventions. It will warn you if you go past the 50 character limit and will truncate any subject line longer than 72 characters with an ellipsis.

So shoot for 50 characters, but it's okay if you reach 72 characters.

### 3. Capitalize the subject line

This is as simple as it sounds. Begin all subject lines with a capital letter.

For example:
- Accelerate to 88 miles per hour

Instead of:
- ~accelerate to 88 miles per hour~

### 4. Do not end the subject line with a period

Trailing punctuation is unnecessary in subject lines. Besides, space is precious when you’re trying to keep them to 50 chars or less.

Example:
- Open the pod bay doors

Instead of:
- ~Open the pod bay doors.~

### 5. Use the imperative mood in the subject line

Imperative mood just means “spoken or written as if giving a command or instruction”. A few examples:
- Clean your room
- Close the door
- Take out the trash

Each of the rules you’re reading about right now are written in the imperative (“Wrap the body at 72 characters”, etc.).

The imperative can sound a little rude; that’s why we don’t often use it. But it’s perfect for Git commit subject lines. One reason for this is that Git itself uses the imperative whenever it creates a commit on your behalf.

For example, the default message created when using `git merge` reads:

```
Merge branch 'myfeature'
```

And when using `git revert`:

```
Revert "Add the thing with the stuff"

This reverts commit cc87791524aedd593cff5a74532befe7ab69ce9d.
```

Or when clicking the “Merge” button on a GitHub pull request:

```
Merge pull request #123 from someuser/somebranch
```

So when you write your commit messages in the imperative, you’re following Git’s own built-in conventions. For example:
- Refactor subsystem X for readability
- Update getting started documentation
- Remove deprecated methods
- Release version 1.0.0

Writing this way can be a little awkward at first. We’re more used to speaking in the indicative mood, which is all about reporting facts. That’s why commit messages often end up reading like this:
- ~Fixed bug with Y~
- ~Changing behavior of X~

And sometimes commit messages get written as a description of their contents:
- ~More fixes for broken stuff~
- ~Sweet new API methods~

To remove any confusion, here’s a simple rule to get it right every time.

**A properly formed Git commit subject line should always be able to complete the following sentence:**

If applied, this commit will _{your subject line here}_

For example:
- If applied, this commit will _refactor subsystem X for readability_
- If applied, this commit will _update getting started documentation_
- If applied, this commit will _remove deprecated methods_
- If applied, this commit will _release version abcd_
- If applied, this commit will _merge pull request #123 from branch_

Notice how this doesn’t work for the other non-imperative forms:
- If applied, this commit will fixed bug with Y
- If applied, this commit will changing behavior of X
- If applied, this commit will more fixes for broken stuff
- If applied, this commit will sweet new API methods

**Remember:** Use of the imperative is important only in the subject line. You can relax this restriction when you’re writing the body.

### 6. Wrap the body at 72 characters

Git never wraps text automatically. When you write the body of a commit message, you must mind its right margin, and wrap text manually.

The recommendation is to do this at 72 characters, so that Git has plenty of room to indent text while still keeping everything under 80 characters overall.

### 7. Use the body to explain what and why vs. how

This commit from Bitcoin Core is a great example of explaining what changed and why:

```
commit eb0b56b19017ab5c16c745e6da39c53126924ed6
Author: Pieter Wuille <pieter.wuille@gmail.com>
Date:   Fri Aug 1 22:57:55 2014 +0200

   Simplify serialize.h's exception handling

   Remove the 'state' and 'exceptmask' from serialize.h's stream
   implementations, as well as related methods.

   As exceptmask always included 'failbit', and setstate was always
   called with bits = failbit, all it did was immediately raise an
   exception. Get rid of those variables, and replace the setstate
   with direct exception throwing (which also removes some dead
   code).

   As a result, good() is never reached after a failure (there are
   only 2 calls, one of which is in tests), and can just be replaced
   by !eof().

   fail(), clear(n) and exceptions() are just never called. Delete
   them.
```

On looking through the entire diff, you realise how much time the author is saving fellow and future committers by taking the time to provide this context here and now. If he didn’t, it would probably be lost forever.

Use the body to explain the problem that this commit is solving. Focus on why you are making this change as opposed to how (the code explains that). Are there side effects or other unintuitive consequences of this change? Here's the place to explain them.

In most cases, you can leave out details about how a change has been made. Code is generally self-explanatory in this regard (and if the code is so complex that it needs to be explained in prose, that’s what source comments are for). Just focus on making clear the reasons why you made the change in the first place—the way things worked before the change (and what was wrong with that), the way they work now, and why you decided to solve it the way you did.

### 8. Separate paragraphs with blank lines

Always insert a blank line between paragraphs. This creates visual separation and improves readability, especially in larger blocks of text.

Incorrect:
```
This is the first paragraph.
This is the second paragraph.
```

Correct:
```
This is the first paragraph.

This is the second paragraph.
```

Use a single empty line between paragraphs. Avoid adding multiple blank lines unless there's a specific reason.

### 9. Use bullet points / numbered lists when appropriate

Use bullet points or numbered lists when presenting multiple related items, steps, or ideas. Lists can improve readability and make content easier to scan.

Use hyphens to created unordered lists or bullet points. For example:

```
What you gain:
- Less work
- More stability
- Automated progress
```

Use numbers to create numbered lists.

```
Run the following commands:
1. `make setup`
2. `make build`
3. `make run`
```

Do not separate bullet points with blank lines.

**Note on list overuse:** Avoid over-formatting with lists. Use the minimum amount of lists / bullet points appropriate to make the content clear and readable. Use lists / bullet points particularly when they are important to clearly express the information.

### 10. Align wrapped text in lists properly

When writing bullet points or numbered lists in plain text, ensure that any wrapped (continued) lines are properly aligned under the start of the text, not the bullet itself. This improves readability.

Always indent wrapped lines with spaces so they line up with the first line's text.

Incorrect (bullet point):

```
- Better stability: Only well-tested, validated libraries reach
production.
```

Correct (bullet point):
```
- Better stability: Only well-tested, validated libraries reach
  production.
```

Incorrect (numbered list):

```
1. For emergencies, a mechanism has been created to temporarily
override the lock.
```

Correct (numbered list):

```
1. For emergencies, a mechanism has been created to temporarily
   override the lock.
```

### 11. (Optional) Use titled sections to organize content

Optionally, add short, descriptive titles to organize related content into sections. Sections make long, complex text easier to navigate and understand.

For example:

```
Add support for user authentication

Backend:
- Implemented API endpoints for login and new user registration.
- Added password hashing and validation.

Frontend:
- Created the Login and Sign Up forms.
- Connected the forms to the new API endpoints.
- Added "protected" and "unprotected" pages.

Testing:
- Added automated tests for the authentication features.
- Manually verified the login and signup workflows.
```

### 12. For complex bug fixes, use the "Issue, Cause, Fix" format

Often, when fixing tricky/complex bugs, the diff does not contain sufficient context about the change. For example, a 2 line diff might fix a crash that gets triggered only in an edge case (say a race condition). Here, it's crucial that the commit message provides sufficient information about the issue, its root cause, and the fix. Since the change is sufficiently complicated, it is okay to include implementation details here.

For such cases, the commit message must have 3 clearly titled sections:
1. **Issue**. This section describes what the issue is — what is not working, what is crashing, what is unexpected, etc.
2. **Cause**. This section describes the root cause of the issue — the exact code path and conditions that trigger it (ex. timing, invalid state, missing guards, etc.)
3. **Fix**. This section describes the fix applied — details about the precise change and rationale, and tests/monitoring added to validate and prevent future regressions.

Each section should be decoupled from the others. The "Issue" section should not talk about the root cause. The "Cause" section should not talk about the fix applied.

For example:

```
Fix null reference crash in login API endpoint

Issue:
- Under high concurrency, the service intermittently crashes during
  login when reading a session from the cache.
- Observed error: NullReferenceException in SessionCache.Get() at
  SessionCache.cs:87.
- Impact: ~0.3% of requests under load.

Cause:
- During login, the authentication flow relies on SessionCache to
  persist and retrieve per-request state.
- The login handler calls SessionCache.Get(sessionId) to resume this
  state early in the request, and later updates or evicts/refreshes
  the entry once authentication completes.
- However, the read/initialization code in SessionCache is not atomic.
  One thread can read an entry while another thread is evicting it.
- Under high concurrency, this results in a race condition where the
  reader reads a null/partially initialized value.
- The login path then dereferences expected properties on this session
  object, resulting in a NullReferenceException.

Fix:
- Made the session initialization and retrieval atomic. This is
  done by:
  - Replacing check-then-add with ConcurrentDictionary.GetOrAdd
    for atomic initialization.
  - Guarding eviction with ReaderWriterLockSlim to prevent concurrent
    reads during removal.
- Also added a stress test that reproduces the failure under concurrent
  access.
```
