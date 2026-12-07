# Stedana landing page

Live site: https://stedana.com (also https://www.stedana.com and https://stedana.pages.dev)

A single static page: the Stedana owner logo (dark-background version), one intro line, and two buttons. Built and launched on 2026-12-07.

- Request Invite: https://docs.google.com/forms/d/e/1FAIpQLSdKg9XECNhhZuizlHPJbwTA2b0KET_vvnYjLecSX4pYDCQKvg/viewform
- Send Feedback: https://docs.google.com/forms/d/e/1FAIpQLSdlq9mc222fOjGTm5RLrBF_r_hUsWCzli0nSghlpJpSXVos7g/viewform

## Files in this folder

- `index.html` — the whole page; styling is inline in the file, no build step.
- `stedana-owner-logo-dark.png` — the logo shown on the page. Copied from `application/apps/web/src/assets/brand/`; it is the dark-background variant, which is why the page background is deep ink green (hex 0d1f1c).
- `favicon.ico`, `favicon-512.png`, `favicon-48.png`, `favicon-32.png`, `apple-touch-icon.png` — browser tab and home-screen icons, generated 2026-12-07 by cropping the house mark out of the logo and placing it on a rounded square of the page background color.

## Where everything lives

- Registrar: Porkbun. stedana.com was registered on 2026-12-02 for USD 11.81, paid through 2027-12-02 (order 12832268). Auto-renew is OFF at Porkbun; renewal is an estimated USD 11.81.
- DNS host: Cloudflare. Porkbun nameservers were replaced on 2026-12-07 with bonnie.ns.cloudflare.com and vasilii.ns.cloudflare.com. The domain stays registered at Porkbun; only DNS moved.
- Hosting: Cloudflare Pages, project name `stedana`, on the free plan. Cloudflare account: dctech92130@gmail.com (the account was created with Google sign-in).
- Total running cost: the domain only. Cloudflare Pages and DNS are free.

## DNS notes

- stedana.com and www.stedana.com are attached to the Pages project as custom domains; Cloudflare manages those records itself.
- The Porkbun email-forwarding records (MX to fwd1.porkbun.com and fwd2.porkbun.com, plus the SPF TXT record) were carried into Cloudflare unchanged and set to DNS only, so Porkbun email forwarding for the domain keeps working.
- The old Porkbun parking records (three A records and the www/wildcard CNAMEs to uixie.porkbun.com) were replaced when the custom domains were attached.
- DNSSEC is off at Porkbun (both registry and Porkbun DNSSEC), as Cloudflare requires for this setup.

## How to update the page

1. Edit the files in this folder.
2. Zip the folder contents (the files themselves, not the folder) into a single zip.
3. In the Cloudflare dashboard, open the `stedana` Pages project, go to Deployments, choose Create new deployment, upload the zip, and deploy.

Note: if the Workers and Pages list does not show the project, the direct dashboard path is the account's Pages view for project `stedana` (dash.cloudflare.com, account af47b25f59f829ac1fea7ceee6b2a6e3, pages/view/stedana).

## Gotchas found during setup (2026-12-07)

- The new Workers upload flow (Create application, Upload your static files) auto-generates the project name and does not let you choose one; it created a Worker named gentle-tooth-a1e0. Use the legacy Pages workflow instead (the "Continue to Pages" link on the create screen), which lets you name the project. The gentle-tooth-a1e0 Worker is a leftover from the first attempt and can be deleted.
- Google sign-in to Cloudflare repeatedly failed inside the automated browser window ("There was a problem with verification"), even with correct password, security code, and phone approval. Signing in from a regular Chrome window worked immediately. The account itself was never the problem.
- Chrome caches favicons aggressively; after a redeploy, check the tab icon in a fresh or incognito tab.
