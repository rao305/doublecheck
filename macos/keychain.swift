import Darwin
import Foundation
import Security

private let service = "io.github.rao305.doublecheck.quickstart"
private let account = "DoubleCheck"
private let maxCredentialBytes = 512

private struct Failure: Error {
    let message: String
    init(_ message: String) { self.message = message }
}

private struct Credentials: Codable {
    let screenshotToken: String
    let linkToken: String
    let openRouter: String
    let tavily: String

    func validate() throws {
        func valid(_ value: String, minimum: Int, maximum: Int) -> Bool {
            (minimum...maximum).contains(value.utf8.count) && value.utf8.allSatisfy {
                (65...90).contains($0) || (97...122).contains($0) ||
                    (48...57).contains($0) || $0 == 45 || $0 == 95
            }
        }
        guard valid(screenshotToken, minimum: 32, maximum: 128),
              valid(linkToken, minimum: 32, maximum: 128),
              screenshotToken != linkToken, screenshotToken != openRouter,
              screenshotToken != tavily, linkToken != openRouter, linkToken != tavily,
              valid(openRouter, minimum: 12, maximum: maxCredentialBytes),
              openRouter.hasPrefix("sk-or-"),
              valid(tavily, minimum: 12, maximum: maxCredentialBytes),
              tavily.hasPrefix("tvly-") else {
            throw Failure("Enter distinct app tokens and valid OpenRouter and Tavily keys.")
        }
    }
}

private func loginKeychain() throws -> SecKeychain {
    let path = FileManager.default.homeDirectoryForCurrentUser
        .appendingPathComponent("Library/Keychains/login.keychain-db").path
    var keychain: SecKeychain?
    guard SecKeychainOpen(path, &keychain) == errSecSuccess, let keychain else {
        throw Failure("Could not open your login Keychain.")
    }
    return keychain
}

private func lookup(_ keychain: SecKeychain) -> [String: Any] {
    [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: service,
        kSecAttrAccount as String: account,
        kSecMatchSearchList as String: [keychain],
    ]
}

private func check(_ status: OSStatus) throws {
    switch status {
    case errSecSuccess:
        return
    case errSecItemNotFound:
        throw Failure("DoubleCheck is not enrolled. Run the enroll command in Mac Terminal.")
    case errSecInteractionNotAllowed, errSecAuthFailed, errSecUserCanceled:
        throw Failure("Unlock your login Keychain and allow the DoubleCheck helper, then retry.")
    default:
        throw Failure("Login Keychain operation failed (macOS status \(status)).")
    }
}

private func trustedAccess() throws -> SecAccess {
    let binary = URL(fileURLWithPath: CommandLine.arguments[0])
        .standardizedFileURL.resolvingSymlinksInPath().path
    var application: SecTrustedApplication?
    try check(SecTrustedApplicationCreateFromPath(binary, &application))
    guard let application else { throw Failure("Could not identify the DoubleCheck helper.") }
    var access: SecAccess?
    try check(SecAccessCreate(account as CFString, [application] as CFArray, &access))
    guard let access else { throw Failure("Could not prepare Keychain access.") }
    return access
}

private func save(_ credentials: Credentials) throws {
    let keychain = try loginKeychain()
    let data = try JSONEncoder().encode(credentials)
    var add = lookup(keychain)
    add.removeValue(forKey: kSecMatchSearchList as String)
    add[kSecUseKeychain as String] = keychain
    add[kSecAttrLabel as String] = account + " quick start"
    add[kSecAttrAccess as String] = try trustedAccess()
    add[kSecValueData as String] = data
    let status = SecItemAdd(add as CFDictionary, nil)
    if status == errSecDuplicateItem {
        try check(SecItemUpdate(
            lookup(keychain) as CFDictionary, [kSecValueData: data] as CFDictionary
        ))
    } else {
        try check(status)
    }
}

private func load() throws -> Credentials {
    var query = lookup(try loginKeychain())
    query[kSecReturnData as String] = true
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    var raw: CFTypeRef?
    try check(SecItemCopyMatching(query as CFDictionary, &raw))
    guard let data = raw as? Data, data.count < 4096,
          let credentials = try? JSONDecoder().decode(Credentials.self, from: data) else {
        throw Failure("DoubleCheck credentials need to be enrolled again.")
    }
    try credentials.validate()
    return credentials
}

private func hidden(_ prompt: String) throws -> String {
    var buffer = [CChar](repeating: 0, count: maxCredentialBytes + 2)
    defer { for index in buffer.indices { buffer[index] = 0 } }
    let value = buffer.withUnsafeMutableBufferPointer { pointer -> String? in
        guard readpassphrase(prompt, pointer.baseAddress, pointer.count, RPP_REQUIRE_TTY) != nil,
              let base = pointer.baseAddress else { return nil }
        return String(validatingCString: base)
    }
    guard let value, !value.isEmpty, value.utf8.count <= maxCredentialBytes else {
        throw Failure("Enrollment needs a hidden response in your Mac Terminal.")
    }
    return value
}

private func enroll() throws {
    guard isatty(STDIN_FILENO) == 1, isatty(STDERR_FILENO) == 1 else {
        throw Failure("Run enrollment in your Mac Terminal.")
    }
    let credentials = try Credentials(
        screenshotToken: hidden("Existing screenshot Shortcut app token: "),
        linkToken: hidden("Separate v2 app token: "),
        openRouter: hidden("Fresh OpenRouter key: "),
        tavily: hidden("Fresh free Tavily developer key: ")
    )
    try credentials.validate()
    fputs("Confirm Tavily is on the free Researcher plan with pay-as-you-go off. Type FREE: ", stderr)
    guard readLine() == "FREE" else { throw Failure("Free Tavily access was not confirmed.") }
    try save(credentials)
    print("DoubleCheck credentials enrolled in your login Keychain.")
}

// The native helper writes only to the selected worker's anonymous input pipe.
private func launch(_ args: [String]) throws {
    guard args.count == 2, ["v1", "v2"].contains(args[1]) else {
        throw Failure("Invalid worker launch.")
    }
    let credentials = try load()
    let mode = args[1]
    let input = try JSONEncoder().encode([
        "app_token": mode == "v1" ? credentials.screenshotToken : credentials.linkToken,
        "provider_key": mode == "v1" ? credentials.openRouter : credentials.tavily,
    ])
    let pipe = Pipe()
    let worker = Process()
    let directory = URL(fileURLWithPath: CommandLine.arguments[0])
        .standardizedFileURL.resolvingSymlinksInPath().deletingLastPathComponent()
    let home = FileManager.default.homeDirectoryForCurrentUser
    let project = mode == "v1"
        ? home.appendingPathComponent("Desktop/DoubleCheck")
        : directory.deletingLastPathComponent().appendingPathComponent("v2-smoke/repo")
    worker.executableURL = project.appendingPathComponent(".venv/bin/python")
    worker.arguments = ["-B", directory.appendingPathComponent("quickstart.py").path, "worker", mode]
    worker.standardInput = pipe
    worker.standardOutput = FileHandle.nullDevice
    worker.standardError = FileHandle.nullDevice
    worker.environment = ["PATH": "/usr/bin:/bin", "HOME": NSHomeDirectory()]
    try worker.run()
    try pipe.fileHandleForWriting.write(contentsOf: input)
    try pipe.fileHandleForWriting.close()
}

do {
    let args = Array(CommandLine.arguments.dropFirst())
    if args == ["enroll"] {
        try enroll()
    } else if args.first == "launch" {
        try launch(args)
    } else {
        throw Failure("Use the DoubleCheck quick-start command.")
    }
} catch let failure as Failure {
    fputs(failure.message + "\n", stderr)
    exit(1)
} catch {
    fputs("DoubleCheck could not complete the Keychain or worker operation.\n", stderr)
    exit(1)
}
