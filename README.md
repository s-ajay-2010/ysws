# YSWS

A universal **You Ship, We Ship** backend with a participant app and an
organizer setup console. The whole site lives in [`full-site/`](full-site/):
see [`full-site/README.md`](full-site/README.md).

```bash
cd full-site
make install && make frontend-install
make migrate
make run            # Django on :8000
make frontend-dev   # React app on :5173, open http://localhost:5173/app/
```
