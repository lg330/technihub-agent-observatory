# rAIdar for Cloudflare

**Agent Radar** sensor

See which AI agents, AI search engines and crawlers visit your website, and which ones prove who they are.
Free beta, observe only: your site answers exactly as before and nothing is blocked.

[![Deploy to Cloudflare](https://deploy.workers.cloudflare.com/button)](https://deploy.workers.cloudflare.com/?url=https://github.com/lg330/technihub-agent-observatory/tree/main/agent-radar-cloudflare)

1. Sign up free at https://observatory.technihub.net/agent-radar/join and choose "Already on Cloudflare".
2. Press the button above and paste the three values from your sign-up page when asked.
3. Add a route for your site to the Worker: Workers & Pages > agent-radar > Settings > Domains & Routes >
   Add > Route (for example `example.com/*`).
4. Open your private report link. Data appears a few minutes after the route is live.

What it sends: for each request, one cleaned line of metadata to TechniHub. Visitor IP addresses become one-way
daily codes inside the Worker (with your own secret, which TechniHub never receives); search text is removed;
no cookies, no page content, no form data. Privacy notice: https://observatory.technihub.net/privacy

`worker.js` is generated from TechniHub's sensor build and holds no scoring logic.
