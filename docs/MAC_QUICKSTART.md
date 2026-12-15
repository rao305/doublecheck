# Mac Keychain quick start

DoubleCheck can start its two existing authenticated Mac services together.
The screenshot API listens on loopback port 8000 and the link API listens
on loopback port 8001. The quick start uses the existing local projects and
leaves the phone's private route settings alone.

## Install and enroll

Use a Mac with the Apple Command Line Tools and the existing DoubleCheck
Python virtual environments. The installer expects the screenshot app under
`~/Desktop/DoubleCheck` and the link pilot under
`~/Library/Application Support/DoubleCheck/v2-smoke`.

From a checkout of this repository, run the installer once.

```sh
zsh -f macos/install.zsh
```

Run enrollment from the Mac's interactive Terminal.

```sh
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" enroll
```

Enter the existing screenshot Shortcut app token, a separate v2 app token,
a fresh OpenRouter key, and a fresh free Tavily developer key at the hidden
prompts. Confirm the free Researcher plan with pay-as-you-go off by typing
`FREE`. If macOS asks, unlock the login Keychain and allow the DoubleCheck
helper. Run enrollment again when a project credential changes.

## Start, check, and stop

```sh
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" start
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" status
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" stop
```

Start waits for each managed backend to reject a missing app token. Status
shows each managed backend's PID. Stop requests a graceful shutdown through
the owner's private Unix sockets. Existing processes started separately
continue under their own launchers. Restarting or logging out may end the
running services. Run start again when needed.

The four credentials share one dedicated generic password item in the
login Keychain. The native helper passes each worker its two credentials
through a private anonymous pipe. Each worker keeps its credentials in
memory for the session. The services use the existing model and Tavily
allowance checks on real requests. The startup health probe sends no tokens
or product data to providers. [Apple Keychain item classes](https://developer.apple.com/documentation/security/item-class-keys-and-values)

## Reload v2 and verify the public pilot

After updating the Tavily key or v2 token, refresh the managed link worker
with its dedicated command. Your screenshot worker continues running.

```sh
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" restart-v2
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" smoke-v2
```

The opt-in smoke checks the prepared public Dyson `965432-01` listing for
`HP09` through the authenticated v2 loopback endpoint. It skips an existing
cache entry and accepts one smoke request per worker. The built-in Tavily
allowance and pay-as-you-go checks run before any search. This command
reports the exact expected manufacturer evidence or a bounded status.

Use `usage-v2` with an updated worker to diagnose the current Tavily key and
free-credit eligibility. The command sends one request to Tavily's read-only
usage endpoint. It prints a category and leaves the worker running.
[Usage API](https://docs.tavily.com/documentation/api-reference/endpoint/usage)

```sh
"$HOME/Library/Application Support/DoubleCheck/quick-start/doublecheck" usage-v2
```
