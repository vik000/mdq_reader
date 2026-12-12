# Broken links

mdq compiles this file without complaint: plain Markdown links are the reader's to check. Each line below
becomes a warning (`MDQ_READER_BROKEN_LINK` or `MDQ_READER_BROKEN_IMAGE`).

- [A document that does not exist](not-there.md)
- [A heading that does not exist](hostile.md#no-such-heading)
- [An anchor missing from this page](#nowhere)
- [A path out of the project folder](../../README.md)

![A picture that does not exist](images/missing.png)

These work: [the hostile sample](hostile.md#hostile-html) and [this page's title](#broken-links).
