# Public listing discovery with Tavily

DoubleCheck v2 can discover an unregistered listing inside an approved public
retailer path. It reads anonymous retailer product markup and requires a
visible product heading, manufacturer, and manufacturer part number (MPN).
It sends the approved manufacturer name and public MPN to Tavily Basic Search.
DoubleCheck independently fetches a candidate from an approved manufacturer
path, proves its MPN matches, and validates a verbatim compatibility quote.
When official structured product data is absent, the adapter can verify
a labeled part number immediately under the single product heading and a
bounded, explicit compatibility list in that product summary. Related
products and competing part labels cannot establish compatibility. Missing
or ambiguous proof yields `cannot_verify`.

The phone's model, photos, Shortcut token, and private page content stay out
of Tavily. The listing URL stays with DoubleCheck and the approved retailer.
Search snippets never serve as evidence. The backend skips redirects,
requires public HTTPS destinations, and fetches pages anonymously. Retailer
HTML has a 1 MB cap. Manufacturer HTML uses the smaller 512 KB cap and strict
UTF-8 decoding.

## Configure the free adapter

1. In the [Tavily dashboard](https://app.tavily.com/), select the free Researcher
   plan, confirm pay-as-you-go is off, and create a developer key under API Keys.
   The free plan does not require a card. [Tavily credits and pricing](https://docs.tavily.com/documentation/api-credits)
2. Make a local policy file with public product path prefixes ending in a
   slash and manufacturer-controlled source paths. Each rule scopes an
   origin and path, independent of individual products. The domains below
   are placeholders. Keep your local config and cache outside the repo.

   ```json
   {
     "retailer_paths": [{"host": "shop.example", "prefix": "/products/"}],
     "manufacturers": {
       "Example Works": {"host": "support.maker.example", "prefix": "/specs/"}
     },
     "max_searches": 10
   }
   ```

3. With the project dependencies installed, start v2 on the Mac.

   ```sh
   zsh run_links.sh --tavily /path/to/policy.json /path/to/research.sqlite3
   ```

   Enter a separate v2 app token at the hidden first prompt, type `FREE` at the
   plan confirmation, then paste the Tavily developer key at the hidden
   `Tavily free developer key` prompt. Keep the provider key on the Mac.
   The launcher binds to `127.0.0.1:8001` and needs no OpenRouter key. V1 stays
   on its own launcher.

Every search first checks the [Tavily usage endpoint](https://docs.tavily.com/documentation/api-reference/endpoint/usage)
for the free plan, an available credit, and explicit zero pay-as-you-go
usage and limit. A missing or unrecognized field stops the search. Basic
Search uses one credit per request. The local budget allows 1–20 searches
per launcher run and the adapter considers at most two results per variant.
The server has no paid fallback.

For a registered manufacturer-direct source, the same loopback endpoint
can run without Tavily using `zsh run_links.sh --direct MANIFEST CACHE`.

The mocked verification is reproducible with
`python -m unittest -v tests.test_tavily_discovery`. A real unregistered listing
and Tavily free-plan account response still need verification under #58.
