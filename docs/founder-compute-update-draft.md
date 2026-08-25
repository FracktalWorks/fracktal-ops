Quick update on the compute-cost question.

**Client-side**: looked seriously at moving DFM/slicing to the browser to cut server load. Not viable for the parts that set price — a customer's browser can't be trusted to report its own print time/cost, that has to come from our server or the price itself becomes spoofable. That's a security boundary, not a preference. Where client-side work *is* safe (UI-only checks, non-binding estimates), it's already there; the pricing-determining slice stays server-side, permanently.

**So the real lever is server capacity, and there's a cheaper option than the $50/mo Render upgrade I flagged before**: GCP Cloud Run. Same 2 services (slicer-service + DFM), but its free tier (renews monthly, not a trial) plausibly covers our current test-mode traffic at $0/mo instead of $50/mo — and it gives more memory per request than Render's fixed 2GB, which is the actual thing that's crashed us twice. Real cost: a real one-time migration effort, and cold starts to manage. Leaving frontend and backend where they are — no reason to move either.

Recommend Cloud Run for those two services. Let me know if you want to green-light it.
