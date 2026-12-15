# Test DoubleCheck links from an iPhone

Make a private duplicate of your existing Shortcut named **DoubleCheck Links**.
The link version uses the Share Sheet's URL input and the separate v2 service.
For a first phone test, use the registered Apple Pencil link in
[Link-first checker](../docs/LINKS.md). The direct route needs no discovery key.

## Prepare the endpoint

Save the example manifest from [Link-first checker](../docs/LINKS.md) in a local
file on the Mac. Start the dedicated server from the DoubleCheck checkout.

```sh
zsh run_links.sh --direct /path/to/manifest.json /path/to/research.sqlite3
```

Enter the separate v2 app token at the hidden prompt. The iPhone needs an
approved private HTTPS endpoint forwarding to the v2 loopback port 8001,
with a path ending in `/v2/check`. Verify that endpoint returns HTTP 401 for
a POST without a token before entering the token on the phone.

## Configure the duplicate

1. Enable **Show in Share Sheet**, select **URLs** as the only accepted type,
   and remove the duplicated screenshot actions. Require one URL. Save
   the shared public product URL in a variable called **Listing URL**.
   Use a canonical HTTPS product link without a query or fragment for this
   test. Use the same **Listing URL** for every request in one run.
2. Add **Get Contents of URL** using the private v2 endpoint. Set **Method**
   to **POST** and **Request Body** to **JSON**. Set the `Authorization`
   header to `Bearer`, a space, and the v2 app token. Keep the duplicate
   private. The only JSON Text field on the initial request is
   `listing_url`, set to **Listing URL**. Read the returned dictionary's
   `state`. [Apple's Shortcuts API guide](https://support.apple.com/guide/shortcuts/apd58d46713f/ios)
3. If the state is `needs_variant`, use **Choose from List** on the returned
   `choices`. Display each `label` with its `id` so identical labels stay
   distinct, and keep the original `id` for the chosen row. Duplicate the
   POST action in this branch and set two JSON Text fields, `listing_url`
   and `variant_id`. Read the new response into the same result variable.
   Stop if the choice is cancelled or the server again asks for a variant.
4. If the latest state is `needs_device`, use **Ask for Input** once for the
   exact device model. Stop if the prompt is cancelled or the input is empty.
   Duplicate the POST action in this branch with three JSON Text fields.
   Send `listing_url` from **Listing URL**, `variant_id` from the latest
   response's `product.id`, and `device_model` from the typed model. Read
   the new response. Stop if the server still asks for input.
5. For `complete`, show `verdict` and `reason` with **Show Result**. If
   `evidence` is present, display its `quote`, `source_url`, and any
   `conditions` and `fetched_at`. A request error ends the Shortcut as a
   failed check. A 401 indicates an app token mismatch, 422 indicates an
   invalid URL or body, and 503 indicates an unavailable source or setup.

The single-variant test only uses the first and device POST actions. Add
the variant branch to test a listing that actually returns multiple choices.

## Record the results

- Share Apple's public Pencil (USB-C) listing from the browser. The first
  response should request only the model. Enter `iPad mini (A17 Pro)`.
  Expect `fits`, the manufacturer quote `iPad mini (A17 Pro)`, the Apple
  Support source, and the stated iPadOS requirement. [Apple Pencil (USB-C) Tech Specs](https://support.apple.com/en-us/121318)
- Share the same listing in a new run and enter `iPad mini (A17)`. Expect
  `cannot_verify` with no evidence. Record the observed verdict.
- Where a listing has several verified variants, check that choosing one
  preserves the shared URL and exact returned variant ID after the model
  prompt. The offline fixture in `test_links.py` verifies this API contract.
- Run the working screenshot Shortcut on text from the same product page
  that omits compatibility, with the same device model. Record both
  observed verdicts and evidence. A missing screenshot quote is a reason
  to compare the source-backed flow, not a finding about the device.

Record results in [#53](https://github.com/rao305/doublecheck/issues/53)
without app tokens, personal screenshots, or private endpoint names.
The phone test remains pending until the owner runs it over private HTTPS.

## Optional guided questions

The existing flow uses the exact-device prompt. To use the additional v2
question types, add `guided` as a Boolean with value `true` in each JSON
request and handle the `needs_fact` state. Show the question and its
manufacturer quote before prompting. Get the kind from `missing_fact.kind`
and preserve all previous answers in the `answers` object. Use Text for
component, part code, and intended use, and a Boolean for condition
confirmation. Preserve the shared URL and selected variant throughout.
See [the request field mapping](../docs/LINKS.md#ask-a-source-backed-question).
