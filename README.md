# YSWS

Tools for Hack Club **You Ship, We Ship** programs:

- [`builder/`](builder/) — the **YSWS Builder**: a site where organizers pick
  how their program works (payouts, multipliers, events, their own review
  pipeline or Ari, ship rules, extras) and get a ready-to-deploy backend in a
  new GitHub repository. See [`builder/README.md`](builder/README.md).
- [`full-site/`](full-site/) — a complete YSWS site: backend, participant app
  and organizer setup console. See [`full-site/README.md`](full-site/README.md).

```bash
cd builder && make install && make web-install
make run        # builder API on :8100
make web-dev    # builder site on http://localhost:5174
```
