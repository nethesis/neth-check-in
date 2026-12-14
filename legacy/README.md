# Legacy

Pieces of the old application kept only as a source to copy from. Nothing here runs.
Delete each piece once the new application has its own version.

- `badge/main.js`: the old AngularJS controller. The badge is built in `printBadge`
  with jsPDF (UMD build, `window.jspdf.jsPDF`): 62×50 mm, landscape, two pages, QR
  code top left, name and surname in Changa, company in Cuprum.
- `badge/main.html`: the old desk page, for reference on what staff were used to.
- `badge/fonts/*.js`: fonts as base64, defining the globals `CHANGA`, `CUPRUM`, `ROBOTO`.
- `badge/lib/qrcode.min.js`: the QR code generator.
- `badge/logo.png`, `badge/favicon.png`: images of the old page.
- `import/eventbrite_hubspot_merge.py`: the old CSV merge. Only its name
  capitalisation rule is still of interest.

The rest of the old application is in the git history of the `master` branch.
