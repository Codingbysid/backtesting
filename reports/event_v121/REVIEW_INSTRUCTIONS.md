# V12.1 review instructions

Launch:

```bash
python3 -m src.event_alpha_v121.run --phase review
```

Open `http://127.0.0.1:8121/item?i=0`.

Enter a reviewer identifier. Label the filing excerpt without looking up parser output. Save or lock the label. Use Uncertain when the excerpt does not support a decision. After a label is locked, add `compare=1` to the URL to see the parser prediction.

Score completed labels:

```bash
python3 -m src.event_alpha_v121.run --phase score --offline
```

Do not treat unlabeled rows as correct.

The candidate queue is `http://127.0.0.1:8121/item?i=0`.
The separate zero-detection document queue is `http://127.0.0.1:8121/recall?i=0`.
