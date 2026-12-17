"""Cryptocurrency: balances and activity on seven chains, sanctions screening, and the identities tied to a wallet."""
from __future__ import annotations

import datetime as dt
import re
from urllib.parse import quote, quote_plus

import httpx

from panoptes.detect import CRYPTO, ETH_RE, wallet_chain
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, patient_get

EVM = {"Ethereum": ("https://eth.blockscout.com", "ETH", "https://etherscan.io/address/"),
       "Base": ("https://base.blockscout.com", "ETH", "https://basescan.org/address/"),
       "Optimism": ("https://optimism.blockscout.com", "ETH", "https://optimistic.etherscan.io/address/"),
       "Arbitrum": ("https://arbitrum.blockscout.com", "ETH", "https://arbiscan.io/address/"),
       "Polygon": ("https://polygon.blockscout.com", "POL", "https://polygonscan.com/address/")}
OFAC = "https://raw.githubusercontent.com/0xB10C/ofac-sanctioned-digital-currency-addresses/lists/sanctioned_addresses_{}.txt"


async def _json(ctx: Context, url: str, **kw):
    try:
        r = await patient_get(ctx, url, headers=API_HEADERS, timeout=25, **kw)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def _day(ts) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).date().isoformat()


class CryptoWalletSource(Source):
    name = "crypto-wallet"
    kinds = ("crypto",)
    description = ("Wallets on Bitcoin, Ethereum (and Base, Optimism, Arbitrum, Polygon), Tron, Litecoin, Dogecoin and "
                   "Solana: balance, activity, tokens, counterparties; US sanctions list check")

    async def search(self, entity: Entity, ctx: Context):
        addr = entity.value.strip()
        if addr.lower().endswith(".eth"):
            return                                  # a name, resolved by web3-identity
        base = dict(source=self.name, target=entity)
        chain = wallet_chain(addr)
        job = {"Ethereum": self._evm, "Bitcoin": self._btc, "Tron": self._tron, "Litecoin": self._cypher,
               "Dogecoin": self._cypher, "Solana": self._solana}.get(chain)
        if chain and chain != "Ethereum":
            yield Finding(category="wallet", title="Chain", value=chain, confidence=0.97, **base)
        if job:
            try:
                async for f in job(addr, chain, ctx, base):
                    yield f
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                ctx.log(f"crypto-wallet: {exc.__class__.__name__}", "warning")
        coin = {"Bitcoin": "XBT", "Ethereum": "ETH", "Tron": "TRX", "Litecoin": "LTC", "Solana": "SOL"}.get(chain)
        if coin:
            listed = await ctx.once(f"ofac-{coin}", lambda: self._ofac(coin, ctx))
            if addr.lower() in listed:
                yield Finding(category="threat", title="Sanctioned wallet (US OFAC)", confidence=0.98,
                              value=f"This {chain} address is on the US Treasury sanctions list", data={"severity": "high"},
                              url="https://sanctionssearch.ofac.treas.gov/", **base)
        url = f"https://www.google.com/search?q={quote_plus(chr(34) + addr + chr(34))}"
        yield Finding(category="lead", title="Web mentions of address", value=url, url=url, confidence=0.5, **base)
        abuse = f"https://www.chainabuse.com/address/{quote(addr)}"
        yield Finding(category="lead", title="Scam reports (Chainabuse)", value=abuse, url=abuse, confidence=0.4, **base)

    async def _ofac(self, coin: str, ctx: Context) -> set[str]:
        try:
            r = await ctx.get(OFAC.format(coin), timeout=25)
            return {x.strip().lower() for x in r.text.split() if len(x) > 20} if r.status_code == 200 else set()
        except httpx.HTTPError:
            return set()

    async def _btc(self, addr, chain, ctx, base):
        d = await _json(ctx, f"https://blockstream.info/api/address/{addr}")
        if not d:
            return
        cs = d["chain_stats"]
        bal = (cs["funded_txo_sum"] - cs["spent_txo_sum"]) / 1e8
        url = f"https://mempool.space/address/{addr}"
        for title, value in (("Balance", f"{bal:.8f} BTC"), ("Total received", f"{cs['funded_txo_sum'] / 1e8:.8f} BTC"),
                             ("Transactions", str(cs["tx_count"]))):
            yield Finding(category="wallet", title=title, value=value, url=url, confidence=0.99, **base)
        txs = await _json(ctx, f"https://blockstream.info/api/address/{addr}/txs") or []
        times = [t["status"].get("block_time") for t in txs if t.get("status", {}).get("block_time")]
        if times:
            yield Finding(category="wallet", title="Last activity", value=_day(max(times)), url=url, confidence=0.95, **base)
        # Inputs signed together are normally one owner's: the standard clustering heuristic.
        same = {}
        for t in txs:
            ins = {(v.get("prevout") or {}).get("scriptpubkey_address") for v in t.get("vin") or []} - {None}
            if addr in ins and len(ins) <= 20:
                for a in ins - {addr}:
                    same[a] = same.get(a, 0) + 1
        for a, n in sorted(same.items(), key=lambda kv: -kv[1])[:15]:
            yield Finding(category="wallet", title="Likely same owner (spent together)", value=a, confidence=0.75,
                          url=f"https://mempool.space/address/{a}", pivots=[Entity("crypto", a)],
                          data={"transactions": n, "note": "coins from both addresses were spent in one transaction; "
                                "CoinJoin transactions can mix different owners"}, **base)

    async def _evm(self, addr, chain, ctx, base):
        import asyncio
        rows = await asyncio.gather(*(_json(ctx, f"{host}/api/v2/addresses/{addr}") for host, _c, _e in EVM.values()))
        for (name, (host, coin, explorer)), d in zip(EVM.items(), rows):
            if not d:
                continue
            wei = int(d.get("coin_balance") or 0)
            if not wei and not d.get("has_token_transfers") and not d.get("has_tokens"):
                continue
            url = explorer + addr
            yield Finding(category="wallet", title="Chain", value=name, url=url, confidence=0.99,
                          data={"contract": d.get("is_contract") or None}, **base)
            usd = ""
            try:
                usd = f" (about ${wei / 1e18 * float(d.get('exchange_rate') or 0):,.0f})" if d.get("exchange_rate") else ""
            except (TypeError, ValueError):
                pass
            yield Finding(category="wallet", title=f"{name} balance", value=f"{wei / 1e18:.6f} {coin}{usd}", url=url,
                          confidence=0.97, **base)
            if d.get("ens_domain_name") and name == "Ethereum":
                yield Finding(category="profile", title="ENS name", value=d["ens_domain_name"], url=url, confidence=0.95,
                              **base)
            tags = [t.get("display_name") or t.get("label") for t in d.get("public_tags") or [] if isinstance(t, dict)]
            if d.get("is_scam") or tags:
                yield Finding(category="threat" if d.get("is_scam") else "wallet",
                              title="Flagged as scam" if d.get("is_scam") else "Public label",
                              value=", ".join(x for x in tags if x) or "marked as a scam by Blockscout", url=url,
                              confidence=0.8, data={"severity": "high"} if d.get("is_scam") else {}, **base)
        tok = await _json(ctx, f"https://eth.blockscout.com/api/v2/addresses/{addr}/tokens", params={"type": "ERC-20"}) or {}
        held = []
        for t in (tok.get("items") or [])[:40]:
            info = t.get("token") or {}
            try:
                amount = int(t.get("value") or 0) / 10 ** int(info.get("decimals") or 0)
                worth = amount * float(info.get("exchange_rate") or 0)
            except (TypeError, ValueError):
                continue
            if worth >= 1:
                held.append((worth, f"{amount:,.2f} {info.get('symbol')} (${worth:,.0f})"))
        if held:
            yield Finding(category="wallet", title="Tokens held", value=", ".join(x for _w, x in sorted(held, reverse=True)[:12]),
                          url=f"https://etherscan.io/address/{addr}", confidence=0.9, **base)
        tx = await _json(ctx, f"https://eth.blockscout.com/api/v2/addresses/{addr}/transactions") or {}
        items = tx.get("items") or []
        if items:
            yield Finding(category="wallet", title="Last activity", value=(items[0].get("timestamp") or "")[:10],
                          confidence=0.95, url=f"https://etherscan.io/address/{addr}", **base)
            named: dict[str, int] = {}
            for t in items:
                for side in (t.get("from") or {}, t.get("to") or {}):
                    label = side.get("ens_domain_name") or side.get("name")
                    if label and (side.get("hash") or "").lower() != addr.lower():
                        named[label] = named.get(label, 0) + 1
            if named:
                yield Finding(category="relationship", title="Transacts with", value=", ".join(
                    f"{k} ({n})" for k, n in sorted(named.items(), key=lambda kv: -kv[1])[:12]), confidence=0.8,
                    url=f"https://etherscan.io/address/{addr}", **base)

    async def _tron(self, addr, chain, ctx, base):
        d = ((await _json(ctx, f"https://api.trongrid.io/v1/accounts/{addr}")) or {}).get("data") or []
        if not d:
            return
        d, url = d[0], f"https://tronscan.org/#/address/{addr}"
        yield Finding(category="wallet", title="Balance", value=f"{int(d.get('balance') or 0) / 1e6:.6f} TRX", url=url,
                      confidence=0.99, **base)
        usdt = sum(int(x.get("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t") or 0) for x in d.get("trc20") or [])
        if usdt:
            yield Finding(category="wallet", title="Tokens held", value=f"{usdt / 1e6:,.2f} USDT", url=url,
                          confidence=0.95, **base)
        if d.get("create_time"):
            yield Finding(category="wallet", title="Wallet created", value=_day(d["create_time"] / 1000), url=url,
                          confidence=0.95, **base)
        if d.get("latest_opration_time"):           # (sic) the API's own spelling
            yield Finding(category="wallet", title="Last activity", value=_day(d["latest_opration_time"] / 1000), url=url,
                          confidence=0.95, **base)

    async def _cypher(self, addr, chain, ctx, base):
        code, coin = {"Litecoin": ("ltc", "LTC"), "Dogecoin": ("doge", "DOGE")}[chain]
        d = await _json(ctx, f"https://api.blockcypher.com/v1/{code}/main/addrs/{addr}")
        if not d:
            return
        url = f"https://live.blockcypher.com/{code}/address/{addr}/"
        for title, value in (("Balance", f"{d.get('balance', 0) / 1e8:.8f} {coin}"),
                             ("Total received", f"{d.get('total_received', 0) / 1e8:.8f} {coin}"),
                             ("Transactions", str(d.get("n_tx", 0)))):
            yield Finding(category="wallet", title=title, value=value, url=url, confidence=0.99, **base)
        seen = [x.get("confirmed") for x in d.get("txrefs") or [] if x.get("confirmed")]
        if seen:
            yield Finding(category="wallet", title="Last activity", value=max(seen)[:10], url=url, confidence=0.95, **base)

    async def _solana(self, addr, chain, ctx, base):
        async def rpc(method, params):
            r = await ctx.post("https://api.mainnet-beta.solana.com", headers=API_HEADERS, timeout=25,
                               json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
            return r.json().get("result") if r.status_code == 200 else None
        url = f"https://solscan.io/account/{addr}"
        bal = await rpc("getBalance", [addr])
        if not bal:
            return
        yield Finding(category="wallet", title="Balance", value=f"{bal.get('value', 0) / 1e9:.6f} SOL", url=url,
                      confidence=0.97, **base)
        sigs = await rpc("getSignaturesForAddress", [addr, {"limit": 25}]) or []
        if sigs and sigs[0].get("blockTime"):
            yield Finding(category="wallet", title="Last activity", value=_day(sigs[0]["blockTime"]), url=url,
                          confidence=0.95, **base)


class Web3IdentitySource(Source):
    """Wallet names and the profiles their owners attached to them."""

    name = "web3-identity"
    kinds = ("crypto", "username")
    description = "ENS, Farcaster, Lens and Basenames: who a wallet says it is, and the wallet, site and accounts behind a handle"

    async def search(self, entity: Entity, ctx: Context):
        v = entity.value.strip()
        if entity.kind == "username":
            if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{2,30}", v.lower()):
                return
            paths = [f"farcaster/{v.lower()}", f"ens/{v.lower()}.eth"]
        elif v.lower().endswith(".eth") or ETH_RE.match(v):
            paths = [v.lower()]
        else:
            return
        seen = set()
        for path in paths:
            d = await _json(ctx, f"https://api.web3.bio/profile/{path}")
            for p in [d] if isinstance(d, dict) else d or []:
                if not isinstance(p, dict) or not p.get("identity") or (p.get("platform"), p["identity"]) in seen:
                    continue
                seen.add((p.get("platform"), p["identity"]))
                for f in self._profile(p, entity):
                    yield f

    def _profile(self, p: dict, e: Entity) -> list[Finding]:
        plat = {"ens": "ENS", "farcaster": "Farcaster", "lens": "Lens", "basenames": "Basenames"}.get(
            p.get("platform"), str(p.get("platform") or "web3").capitalize())
        if plat not in ("ENS", "Farcaster", "Lens", "Basenames"):
            return []
        handle = p["identity"]
        url = {"Farcaster": f"https://farcaster.xyz/{handle}", "Lens": f"https://hey.xyz/u/{handle.removesuffix('.lens')}"}.get(
            plat, f"https://app.ens.domains/{handle}")
        # a .eth name anybody can buy: the same word as a handle says little about whose it is
        conf = 0.9 if e.kind == "crypto" else 0.85 if plat == "Farcaster" else 0.45
        base = dict(source=self.name, target=e, url=url)
        out = [Finding(category="account", title=plat, value=url, confidence=conf, data={k: x for k, x in {
            "handle": handle, "display_name": p.get("displayName"), "created": (p.get("createdAt") or "")[:10],
            "bio": p.get("description"), "avatar": p.get("avatar")}.items() if x}, **base)]
        addr = p.get("address") or ""
        if re.fullmatch(r"0x[0-9a-fA-F]{40}", addr) and addr.lower() != e.value.lower():
            out.append(Finding(category="wallet", title=f"{plat} wallet", value=addr, confidence=conf,
                               pivots=[Entity("crypto", addr)], **base))
        if p.get("email"):
            out.append(Finding(category="email", title=f"{plat} email", value=p["email"].lower(), confidence=conf,
                               pivots=[Entity("email", p["email"].lower())], **base))
        if p.get("location") and not re.search(r"earth|world|internet|metaverse|everywhere|on-?chain", p["location"], re.I):
            out.append(Finding(category="location", title=f"{plat} location", value=p["location"], confidence=conf * 0.9, **base))
        for site, link in (p.get("links") or {}).items():
            if site in ("farcaster", "lens") or not isinstance(link, dict) or not link.get("handle"):
                continue
            h = link["handle"].lstrip("@")
            if site == "website":
                piv = [Entity("domain", h.lower().split("/")[0])] if "." in h else []
            else:
                piv = [Entity("username", h)] if re.fullmatch(r"[\w.\-]{3,39}", h) else []
            out.append(Finding(category="profile", title=f"{plat} linked {site}", value=link.get("link") or h,
                               confidence=conf, pivots=piv, **base))
        return out


__all__ = ["CryptoWalletSource", "Web3IdentitySource", "CRYPTO"]
