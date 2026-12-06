# RecoverReady demo · UC02 · Team T10

**Demo video:** https://youtu.be/5MC3dwIss78

The three-minute recording covers the Identity Services replay, a blocked cyber decision, readiness tools, and two isolated validation exercises.

For the live demo, start the app with `docker compose up --build` and open `http://127.0.0.1:8080`.

1. In **Input catalog**, choose the Identity replay baseline. Select incident SCN002 and keep only Identity Services (WL009) selected. Under **Change recovery assumptions**, choose **Forecast** and plan. Confirm point RP00733, 7 minutes of loss and estimated completion of 50 minutes 20 seconds.
2. Change only **Input catalog** to the latest-point integrity failure variant and plan. Check **Cross-catalog replay** for unchanged nominal completion. Check the rejected RP00733, selected RP00735, 25-minute estimated loss, 18-minute cost of skipping the unsafe copy, and archive hashes on each saved run.
3. Select TGT003 under **Destination or source** and enter **100** for **Host free GB**, leaving **Repository free GB** blank. Plan and show the 50 GB shortfall, the Identity Operations action and potential Mobile Banking impact. Clear the host override, enter **400** Mbps, and replan to show 1 hour 15 minutes 20 seconds nominal completion.
4. Return to the organizer archive and choose **Ransomware clean-room decision**. Plan and show the rejected copies. Choose **Accidental file deletion**, plan, approve the isolated fixture and run the file exercise. Repeat with the database corruption scenario to see the SQLite integrity and known-query checks. Compare the measured exercise runtime with the separately labeled modeled estimate. Download the evidence JSON and decision report.
