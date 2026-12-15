# Demo scene captures (real browser, real clicks)

Captured from a live session against `api/server.py` with a freshly seeded
demo DB (see main README for run instructions).

| Scene | File | Shows |
|---|---|---|
| 1 Login | scene1-login.png | member-a pre-filled, clean sign-in |
| 2 Benefits | scene2-benefits-rm30.png | Signed in as member-a; Care RM 30.00 available, 30 points, 2 SETTLED reservations |
| 3 Reserve | scene3-reserved-rm10.png | After tapping Reserve transport: RESERVED row (RM 20.00), balance RM 30 -> RM 10, RM 20 held |
| 4 Role gate | scene4-impact-role-gate.png | Impact report correctly denied for member role (auditor-only action) — permission boundary working as designed |

All data synthetic; no funds moved. Scene 4 demonstrates the engine's
role-based access control: `social_impact` is an auditor action.
