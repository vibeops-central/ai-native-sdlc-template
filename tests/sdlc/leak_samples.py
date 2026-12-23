"""Made-up secrets in made-up lines, and ordinary lines that hold none.

    python tests/sdlc/leak_samples.py            how many leak, and how many ordinary lines get masked
    python tests/sdlc/leak_samples.py --show     the lines behind those numbers

Written before the masking was changed to deal with them. The even half was looked at while
changing it. The odd half was only ever counted, so its number is the one to trust.
No value here ever opened anything: they are drawn from a fixed random seed.
"""

from __future__ import annotations

import random
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

_draw = random.Random(20261223)
ALNUM = string.ascii_letters + string.digits


def _of(letters: str, n: int) -> str:
    return "".join(_draw.choice(letters) for _ in range(n))


def _word() -> str:
    """The kind of password a person makes up."""
    return _draw.choice(["Winter", "otter", "Blue", "kettle", "Umhlanga", "tiger", "Paper"]) + _draw.choice(["-", "_", "", "!"]) \
        + _draw.choice(["Lamp", "rain", "Stone", "bus", "Mango"]) + str(_draw.randint(10, 9999)) + _draw.choice(["", "!", "#", "$x"])


def _hex(n: int) -> str:
    return _of("0123456789abcdef", n)


def _aws() -> str:
    value = _of(ALNUM + "/+", 40)
    return value if "/" in value[1:-1] and any(c.isdigit() for c in value) else _aws()


W = _word
A = lambda n: (lambda: _of(ALNUM, n))  # noqa: E731
H = lambda n: (lambda: _hex(n))  # noqa: E731
P = lambda start, make: (lambda: start + make())  # noqa: E731

# (lines, the makers of the secrets that replace {0}, {1} ... in them)
_LEAKS: list[tuple[str, list]] = [
    ("password is {0}", [W]),
    ("2026-11-20T10:00:00Z WARN the db password was {0}, please rotate it", [W]),
    ("log in as admin with password {0} and look at the queue", [W]),
    ("Password for the staging box: {0}", [W]),
    ("the new pin is {0}", [lambda: str(_draw.randint(1000, 9999))]),
    ("temp pass -> {0}", [W]),
    ("the token we use is {0}", [H(32)]),
    ("use api key {0} for the sandbox", [A(24)]),
    ("secret (prod): {0}", [A(20)]),
    ("pw: {0}", [W]),
    ("credentials: admin / {0}", [W]),
    ("I can get in with {0} on the old server", [W]),
    ("a senha do servidor é {0}", [W]),
    ("tokens: [{0}, {1}]", [A(18), A(18)]),
    ('{{"api_keys": ["{0}", "{1}"], "count": 2}}', [H(24), H(24)]),
    ("valid tokens = {0}, {1}, {2}", [A(12), A(12), A(12)]),
    ("tokens:\n  - {0}\n  - {1}\nregion: eu", [A(16), A(16)]),
    ("API keys found in env:\n* {0}\n* {1}", [H(32), H(32)]),
    ("SECRETS=({0} {1})", [A(14), A(14)]),
    ('"passwords": [\n  "{0}",\n  "{1}"\n],', [W, W]),
    ("- name: DB_PASSWORD\n  value: {0}", [W]),
    ('{{"name": "API_TOKEN", "value": "{0}"}}', [A(22)]),
    ("user,password,role\nnaledi,{0},admin", [W]),
    ("| password | {0} |", [W]),
    ("Password\n{0}", [W]),
    ("{0}", [_aws]),
    ("rotated {0} / {1} this morning", [P("AKIA", lambda: _of(string.ascii_uppercase + "234567", 16)), _aws]),
    ("storage key {0}==", [lambda: _of(ALNUM + "/+", 86)]),
    ("got ya29.{0} back from the refresh", [lambda: _of(ALNUM + "_-", 60)]),
    ("client {0} was copied by hand", [P("GOCSPX-", lambda: _of(ALNUM + "_-", 28))]),
    ("app registration {0}", [lambda: _of(ALNUM, 3) + "8Q~" + _of(ALNUM + "_~", 34)]),
    ("doctl {0} said 401", [P("dop_v1_", H(64))]),
    ("hub said 401 to {0}", [P("hf_", A(34))]),
    ("shop said 401 to {0}", [P("shpat_", H(32))]),
    ("twilio {0} expired", [P("SK", H(32))]),
    ("warehouse {0} expired", [P("dapi", H(32))]),
    ("bot {0} was kicked", [lambda: str(_draw.randint(10**8, 10**9)) + ":AA" + _of(ALNUM + "_-", 33)]),
    ("POST https://hooks.example.com/services/T0{0}/B0{0}/{1} 404", [lambda: _of(string.ascii_uppercase, 7), A(24)]),
    ("GET /export.csv?sig={0}&page=2 403", [lambda: _of(ALNUM, 43) + "%3D"]),
    ("GET /o?X-Amz-Signature={0}&X-Amz-Date=20261120 403", [H(64)]),
    ("curl -u admin:{0} https://api.example.com/health", [W]),
    ("mysql -u root -p{0} shop", [W]),
    ("sshpass -p {0} ssh deploy@203.0.113.9", [W]),
    ("export STRIPE_KEY={0}", [A(26)]),
    ("Server=db;Uid=shop;Pwd={0};Database=shop", [W]),
    ("password\t{0}\tlast changed in May", [W]),
    ("one time code 482913 was {0}", [lambda: str(_draw.randint(100000, 999999))]),
    ("your verification code is {0}", [lambda: str(_draw.randint(100000, 999999))]),
    ('"SecretString": "{{\\"username\\":\\"shop\\",\\"password\\":\\"{0}\\"}}"', [W]),
    ("access key id and secret: {0} {1}", [P("ASIA", lambda: _of(string.ascii_uppercase + "234567", 16)), _aws]),
    ("passcode {0} for the call", [lambda: str(_draw.randint(100000, 999999))]),
    ("Reset the password to {0} for now", [W]),
    ("env: {{'DB_PASS': '{0}', 'HMAC_KEY': '{1}'}}", [W, H(40)]),
    ("the webhook secret should be {0} not the old one", [H(32)]),
    ("tried passwords {0}, {1} and {2}", [W, W, W]),
    ("bearer: {0}", [A(40)]),
    ("refresh_tokens={0};{1}", [A(30), A(30)]),
    ("npmrc //registry.example.com/:_authToken={0}", [H(36)]),
    ("license key {0}", [lambda: "-".join(_of(string.ascii_uppercase + string.digits, 5) for _ in range(5))]),
    ("keys:\n  signing: {0}\n  encryption: {1}", [_aws, _aws]),
]
_THROWAWAY: list[tuple[str, list[str]]] = []
for _text, _makers in _LEAKS:
    _values = [make() for make in _makers]
    _THROWAWAY.append((_text.format(*_values).replace("{{", "{").replace("}}", "}"), _values))
LEAKS = _THROWAWAY

ORDINARY = """\
ValueError: password is required
the password is too short, it needs 12 characters
password is wrong for user 12
the password was reset by an admin at 10:04
Password for user 12 has expired
token is invalid
the token is expired, asking for a new one
token was revoked two minutes earlier
401 because the api key is missing from the config
api key not found
the secret is not mounted in this pod
secret is read from the vault at start
the pin is not set
pin is locked after three tries
credentials are read from the environment
auth is down again
passwords must match
tokens: 1532 used, 2468 left
max_tokens: 4096
tokens per minute: 40000
tokens=1532 prompt=1200 completion=332
the cookie is set by the proxy
passcode screen does not open on old phones
Reset the password to unlock the account
use api key authentication for this route
verification code sent to the customer
one time code is valid for ten minutes
no password supplied for user shop
the signature is wrong because the clock is off
KeyError: 'token'
KeyError: 'currency'
TypeError: get_token() takes 1 positional argument but 2 were given
AttributeError: 'NoneType' object has no attribute 'password'
jwt.exceptions.ExpiredSignatureError: Signature has expired
psycopg2.OperationalError: fe_sendauth: no password supplied
FATAL: password authentication failed for user in pool 3
File "/srv/app/src/shop/auth/token_store.py", line 41, in read_token
    at refreshToken (/srv/app/web/auth/session.js:88:13)
    at com.example.shop.PaymentAuthorizationServiceFactoryBean.create(PaymentAuthorizationServiceFactoryBean.java:142)
    at Object.<anonymous> (/srv/app/node_modules/@shop/checkout-components/dist/index.esm.js:1:20344)
commit 4210ad89e5b0c1d2e3f4a5b6c7d8e9f0a1b2c3d4
image sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 pulled
trace_id=4bf92f3577b34da6a3ce929d0e0e4736 span_id=00f067aa0ba902b7
request 6f1c2f64-9d5e-4a43-9d0e-2b1f3f0f9a11 took 1204 ms
pod checkout-7d9f8b6c5d-x2x9k restarted
pod/checkout-worker-canary-7d9f8b6c5d-x2x9k OOMKilled
s3://shop-exports/2026/11/20/orders-part-00017.parquet not found
GET /invoice/ORD-000031?page=2&sort=created_at 500
GET /static/js/checkout.9a8b7c6d.chunk.js 404
POST /api/v2/customers/lookup-by-reference 422
order ORD-000031 total 1204.50 ZAR
flag NEW_CHECKOUT_FLOW_V2 is on for 10 percent
config key payments_url was renamed to gateway_url
key: value pairs are read top to bottom
primary key is order_id
the key is in the wrong table
foreign key orders_customer_id_fkey violated
region: eu-west-1
arn:aws:lambda:eu-west-1:000000000000:function:shop-checkout-worker
listening on 127.0.0.1:8080
retry 3 of 5 in 2000 ms
the build is 2026.11.20-1204 and passes
expected 'application/json' but got 'text/html; charset=utf-8'
SELECT id, amount FROM orders WHERE customer_id = 31 LIMIT 50
ERROR 1062 (23000): Duplicate entry '31-2026-11-20' for key 'orders.by_day'
deploy finished: checkout-web v2.14.0 in 3m12s
the user is signed in but the session is empty
Basic checks pass
user,role,region
- name: PAYMENTS_URL
  value: https://pay.example.invalid/charge
- name: LOG_LEVEL
  value: debug
CONFIG/shop/Checkout2/PaymentsGatewayDefaultTimeoutSeconds is 20
src/shop/features/Checkout2/PaymentGatewayAdapterTests.cs
the pass rate is 97 percent
all tests pass in 41 seconds
the secret santa page is slow
we pass the order to the gateway
Authorization header is missing""".split("\n")


# Twenty more, written after the rules were finished, scored once and not fixed.
_LATE: list[tuple[str, list]] = [
    ("Priya wrote: just type {0} when it asks", [W]),
    ("root's password got changed to {0} last night", [W]),
    ("PASSWORD ={0}", [W]),
    ("login failed for shop using '{0}'", [W]),
    ("here are the creds\nadmin\n{0}", [W]),
    ("wifi key: {0}", [W]),
    ("old_token => {0}, new_token => {1}", [H(40), H(40)]),
    ("[auth] sending header X-Auth: {0}", [A(28)]),
    ("jdbc:postgresql://db/shop?user=shop&password={0}", [W]),
    ('{{"Credentials": {{"SessionToken": "{0}", "SecretAccessKey": "{1}"}}}}', [A(120), _aws]),
    ("kubectl create secret generic db --from-literal=pw={0}", [W]),
    ("ENV DB_PASS {0}", [W]),
    ("the backup codes are {0} {1} {2}", [H(8), H(8), H(8)]),
    ("Le mot de passe est {0}", [W]),
    ("dsn=https://{0}@o1.ingest.example.com/2", [H(32)]),
    ("pwd={0}&next=/home", [W]),
    ("PIN: {0}, ask for Sam", [lambda: str(_draw.randint(1000, 9999))]),
    ("export AWS_SECRET_ACCESS_KEY={0}", [_aws]),
    ("SEED PHRASE: {0}", [lambda: "kettle bus lamp rain otter stone paper mango tiger blue winter lamp"]),
    ("vault kv put shop/db value={0}", [A(26)]),
]
LATE = []
for _text, _makers in _LATE:
    _values = [make() for make in _makers]
    LATE.append((_text.format(*_values), _values))
LATE_ORDINARY = """\
the login page takes 14 seconds on Tuesdays
session 41 closed by peer
secrets manager returned 200 in 12ms
password policy v2 is live since 2026-11-01
key 'orders' is missing from the reply
token bucket is empty, 429 for 30s
the api key check runs before the rate limit
upgrading auth-service from 3.4.1 to 3.5.0
access key rotation runs on day 90
E1101 no-member in checkout2.py
AssertionError: expected Status200 but got Status500
cache key user:31:cart expired
GET /password/reset?step=2 302
the login for branch 12 is slow
credential provider chain gave up after 3 tries
job nightly-export-2026-11-20 failed
pin the version to 2.14.0
bearer realm="shop", error="invalid_token"
passwords table has 1204 rows
token count 8192 is over the limit""".split("\n")


def score(leaks=LEAKS, ordinary=ORDINARY) -> dict:
    import incident
    leaked, masked, warned = [], [], 0
    for i, (text, values) in enumerate(leaks):
        masker = incident.Masker()
        out = "\n".join(masker.lines(text.replace("\t", "    ").split("\n")))
        if any(v in out for v in values):
            leaked.append((i, text, out, bool(getattr(masker, "doubts", None))))
    for i, text in enumerate(ordinary):
        masker = incident.Masker()
        out = masker.lines([text])[0]
        if out != text:
            masked.append((i, text, out))
        warned += bool(getattr(masker, "doubts", None))
    return {"leaked": leaked, "masked": masked, "warned": warned}


def main(argv: list[str]) -> int:
    found = score()
    for name, half in (("even half, looked at while fixing", 0), ("odd half, only ever counted", 1)):
        print(f"{name}: {sum(i % 2 == half for i, *_ in found['leaked'])} of {len(LEAKS[half::2])} leak, "
              f"{sum(i % 2 == half for i, *_ in found['masked'])} of {len(ORDINARY[half::2])} ordinary lines masked")
    print(f"of the {len(found['leaked'])} that leak, {sum(x[3] for x in found['leaked'])} set off the warning, "
          f"and so did {found['warned']} of the {len(ORDINARY)} ordinary lines")
    late = score(LATE, LATE_ORDINARY)
    print(f"written after the rules: {len(late['leaked'])} of {len(LATE)} leak, {len(late['masked'])} of {len(LATE_ORDINARY)} ordinary "
          f"lines masked. Warned about {sum(x[3] for x in late['leaked'])} of the leaks and {late['warned']} ordinary lines")
    if "--show" in argv:
        # Only the even half, so that the odd one stays unseen.
        for key in ("leaked", "masked"):
            print(f"\n{key}")
            for i, text, out, *_ in found[key] + (late[key] if "--all" in argv else []):
                if i % 2 == 0 or "--all" in argv:
                    print(f"{i:>3} {text!r}\n    {out!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
