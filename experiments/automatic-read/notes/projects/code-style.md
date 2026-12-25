# Code Style Preferences
## Tests
Name tests after behaviour, one assertion group each, with given, when and then comments. Avoid mocks for code we own.
## Errors
Wrap errors with what was being done, for example "reading config: ...". Never log and rethrow.
## Commits
Imperative subject under 60 characters, prefixed with the ticket number. No squash merges on long branches.
