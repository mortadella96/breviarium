# Security

Breviarium is a single-user local application. Report vulnerabilities privately
through the repository owner's GitHub contact; do not attach real cookies,
videos, transcripts, vault contents or diagnostic files containing personal data.

## Boundaries

- The HTTP server binds to 127.0.0.1 and checks Host, Origin and Fetch Metadata.
  Requests to the local llama.cpp engine use direct loopback connections.
- Base engine and model downloads are checked against pinned SHA-256 digests.
- Mutations require a random per-launch token and bounded request bodies.
- Request read timeouts and a concurrent-client limit bound local resource use.
- CSP, same-origin resource policy, nosniff and frame restrictions protect the UI.
- Uploaded files and served/exported assets are confined to their intended paths.
- Saves use private, unique temporary files and atomic replacement. Symlink
  destinations are refused; edited personal notes have hash-based protection.
- Social input is HTTPS and host-restricted. TikTok uses its restricted extractors;
  Instagram accepts post/reel URLs only, isolates gallery-dl configuration and
  limits each media redirect to HTTPS Instagram/Meta CDN hosts.
  TLS verification remains enabled. No third-party download service is used.
- Inference workers deny Python network operations and run offline. This is a
  library-level boundary, not an OS sandbox or protection against malicious native
  code. Run only trusted dependencies and publisher model weights.
- The application data directory is owner-only. TikTok and Instagram cookies are isolated and stored with
  owner-only permissions; they are never committed or sent to inference.

- Telegram is opt-in. The bot credential is stored in the private data directory
  with owner-only permissions. The inbox accepts messages from a single private
  chat paired with a time-limited random code. It reuses the local social URL
  validator. Telegram requests use direct HTTPS, reject redirects and carry no media
  or analysis text. The chat receives job status, title and elapsed time.


## Checks performed

The 16 November 2026 review covered HTTP handling, file paths, atomic writes,
post-description handling, dependency advisories and repository contents.
No known dependency advisories were reported by pip-audit for the checked base
and quality environments at that time. Tests and advisory checks do not prove
that every vulnerability has been eliminated.

A local user with the same OS account can access that account's files and
localhost services. The Windows archive uses the current user’s Local AppData directory and its inherited ACLs.
The app is not designed to expose its HTTP port to a network or multiple users.
