# Guided DoubleCheck links from the iPhone Share Sheet

Use a separate Shortcut named **DoubleCheck Links**. If you have the
credential-free **DoubleCheck Links Guided Draft**, start with its comment
and URL input action. Finish the actions below before enabling it in the
Share Sheet. Keep the private HTTPS endpoint and v2 app token in your own
copy.

## Prepare the endpoint

Use the guided-capable v2 build and an approved private HTTPS endpoint ending
in `/v2/check`. For a first
phone test, an operator can run the [manufacturer-direct Apple manifest](../docs/LINKS.md#configure-an-approved-manufacturer-source)
on the separate v2 server. Verify the HTTPS endpoint rejects an unauthenticated
POST with HTTP 401 before adding the token.

## Build the Shortcut

1. **Receive URLs from the Share Sheet.** Accept only **URLs**. Use
   **Get URLs from Input** on **Shortcut Input**, **Count**, and **If**
   to require exactly one public HTTPS product link. Stop for a missing URL,
   query, or fragment. Store the URL once as **Listing URL**.
2. **Set the request state.** Create an empty **Answers** dictionary.
   Create a **Request** dictionary with `listing_url` from **Listing URL**,
   Boolean `guided` set to true, and the empty dictionary as `answers`.
   Add a variant or device model only when the server asks for it.
3. **Repeat six times.** Convert **Request** to JSON text with **Get Text
   from Input**. Pass that text to **Set Name** as `request.json` and use
   its output as the **File** request body in **Get Contents of URL**.
   Set **Method** to **POST**, point it at the private v2 endpoint, and set
   the `Content-Type` header to `application/json`. Set `Authorization`
   to `Bearer`, a space, and the private v2 app token. Read the response
   with **Get Dictionary from Input**. This uses one HTTP action and leaves
   the JSON encoding to Shortcuts. [Apple's API request guide](https://support.apple.com/guide/shortcuts/apd58d46713f/ios)
4. **Branch on the returned state.** Use the table below. After each answer,
   use **Set Dictionary Value** and assign its output back to the named
   variable. Put the updated **Answers** dictionary back into **Request**
   after each nested change. Use **Stop This Shortcut** after a final
   result or an error. If the sixth response still asks a question, stop
   with **Cannot verify compatibility within six requests** before prompting.

| State | Action |
| --- | --- |
| `needs_variant` | Make a dictionary of labels plus IDs pointing to the matching IDs. Use **Choose from List** and write the resulting ID to `Request.variant_id`. Stop if a variant was already selected. |
| `needs_device` | Show the question, `missing_fact.quote`, and `missing_fact.source_url`. Use **Ask for Input** with Text and write the answer to `Request.device_model`. |
| `needs_fact` | Show the same source fields. For `component_model`, `part_code`, or `intended_use`, use **Ask for Input** with Text and write the result to the matching **Answers** key. For `condition_met`, offer Yes, No, and Not sure with **Choose from Menu**. Write Boolean true only for Yes. |
| `complete` | Format the verdict and reason as text. For a fit or exclusion, require the exact quote and source URL. If there are conditions, qualify the verdict with “under the stated conditions” and show them. Use **Show Result** and stop. |

Stop before processing a response if its `product.id` conflicts with the
selected ID. For device and fact questions, retain `product.id` as
`Request.variant_id` if you have no selected ID. Stop if the server asks
for an already answered field. A cancelled choice, blank
answer, unknown answer, No, or Not sure ends with **Cannot verify
compatibility**. An unrecognized state, missing question source, or HTTP
error ends as **Check failed**. Leave the request state in memory for this
run only. [Apple's guide to dictionaries and choices](https://support.apple.com/guide/shortcuts/apd43b69f337/ios)

## Verify the flow

The [offline reference client](guided_flow.py) follows the same request
loop. Run it against the repository's synthetic authenticated API tests.

```sh
python -m unittest -v tests.test_guided_share_flow
```

These fixtures cover variant selection followed by several source-backed
questions, preservation of prior answers, a readable result, and safe
stopping on unknown answers and errors.

On iPhone, after the separate Shortcut is configured, share the registered
Apple Pencil (USB-C) product link into **DoubleCheck Links**. Check that the
model prompt shows Apple’s source quote. Enter `iPad mini (A17 Pro)` and
compare the verdict, exact quote, and iPadOS requirement against the Apple
source. In a new run try `iPad mini (A17)` and expect an abstention. Record
observed outcomes and compare with the screenshot flow under
[#53](https://github.com/rao305/doublecheck/issues/53).
[Apple Pencil Tech Specs](https://support.apple.com/en-us/121318)

The native actions, private iPhone connection, and Shortcut import have yet
to be verified on a phone. Use the draft or build the actions locally to
keep the endpoint and token out of a shared export.
