# Hostile HTML

Everything below is written to attack a browser. Rendered by mdq-reader, none of it may run or load anything.

<script>alert("script tag")</script>

<img src="x" onerror="alert('onerror')">

<a href="javascript:alert('js link')">a javascript: link</a> and [a Markdown one](javascript:alert(1)).

<iframe src="https://example.com"></iframe>

<form action="https://example.com"><input name="password" type="password"><button>Send</button></form>

<svg onload="alert('svg')"><circle r="10"/></svg>

<style>body { display: none; }</style>

<p style="position:fixed;top:0;left:0;width:100%;height:100%;background:red">style overlay</p>

<img src="https://tracker.example.com/pixel.gif" alt="remote image (its src is removed)">

<object data="x.swf"></object><embed src="x.swf">

<div onclick="alert('click')">click me</div>

If you can read this line, the page rendered and nothing above ran.
