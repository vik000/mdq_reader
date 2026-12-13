# Links

Click each one. In the app, web and mail links open in your browser or mail app; everything else stays in this
window.

## Should work

- [A heading in this file](#should-fail-politely)
- [Another file](kitchen-sink.md)
- [A heading in another file](kitchen-sink.md#tables)
- [A heading in a long file](long-read.md#chapter-33)
- [A file with a space and an accent](café%20notes.md)
- [A web page](https://example.com) (opens in your browser)
- [An email](mailto:someone@example.com) (opens your mail app)
- An autolink: <https://example.org>

## Should fail politely

- [A file outside this folder](../10-packages/report.mdq) (outside the root: refused)
- [A file that does not exist](nowhere.md)
- [A heading that does not exist](kitchen-sink.md#no-such-heading)
- [A script link](javascript:alert('link ran')) (must do nothing)
- [A file link](file:///etc/passwd) (must do nothing)
