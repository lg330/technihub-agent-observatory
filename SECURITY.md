# Security

The listener node is meant to be probed by outside software. It is therefore built to give
nothing away and to fail closed:

- It runs on its own server, separate from technihub.net and any TechniHub system.
- It runs as a non-root user in a container, behind a reverse proxy with TLS.
- Request bodies are capped at 16 KB.
- Each client is rate limited (60 requests a minute after a burst of 20).
- Responses are fixed text; request content is never echoed back.
- No tools, files, shells or outbound calls are exposed.
- The node only appends sanitized events. It has no read API.

To report a vulnerability, please use the contact page at https://technihub.net/contact/ and
do not open a public issue.
