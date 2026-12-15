# Set up a duplicate Double Check Shortcut

Use a duplicate of the working Shortcut. Its share sheet input should be Images.
Keep its existing Extract Text from Image action and verify that a test image
produces text before adding the API actions.

## Prepare the Mac

For a Mac with both services installed, use the optional
[Keychain quick start](../docs/MAC_QUICKSTART.md).

Create a separate random app token with
`python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Keep it in a
private password manager. Start `zsh run_openrouter.sh --shortcut` and enter the
app token and provider key at their separate hidden prompts. The service listens
on `127.0.0.1:8000`. The iPhone needs an owner-approved private HTTPS URL
forwarding to that listener. An iPhone using loopback reaches itself.

## Configure the duplicate

1. After Extract Text from Image, add Ask for Input twice for the full device model
   and the accessory type. Use text for both.
2. Add Get Contents of URL with the private HTTPS URL ending in `/check`. Select
   POST and JSON. Add an Authorization header with `Bearer`, a space, and the app
   token. Keep the duplicate private if the token is saved inside it.
3. Add three Text fields in the JSON body. Map `device_model` and
   `accessory_type` to the prompts and `listing_text` to the Extract Text result.
4. Read `verdict`, `reason`, and `evidence` from the returned dictionary. Use Show
   Result for the verdict and reason. Include the quote only when present.
5. Test with a synthetic screenshot. Try an exact device and a nearby suffix.
   Handle a failed request separately from a successful `cannot_verify` verdict.
   A 401 indicates an invalid app token, 413/422 indicates an input problem, and
   503 indicates an unavailable configuration or provider.

Replacing the app token requires restarting the protected service and updating
the duplicate's Authorization header. The model provider key stays on the Mac.
