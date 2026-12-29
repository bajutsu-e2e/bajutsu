// The app half of the reset isolation probe (BE-0592 unit 1, scripts/ios_reset_probe.py): state only
// an app can write and read back. Launched with `seed` it writes each kind first; either way it
// reports what it can still see to tmp/report.json, which the probe reads from the host.
import Security
import SwiftUI
import UserNotifications

private let group = "group.dev.bajutsu.resetfixture"
private let key = "be0592-probe"

private let keychainItem: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrAccount as String: key,
]

private func seed() async {
    UserDefaults.standard.set(true, forKey: key)
    UserDefaults(suiteName: group)?.set(true, forKey: key)
    // The preference daemon persists lazily, and the wipe should meet the plists on disk.
    UserDefaults.standard.synchronize()
    UserDefaults(suiteName: group)?.synchronize()
    SecItemDelete(keychainItem as CFDictionary)
    var add = keychainItem
    add[kSecValueData as String] = Data(key.utf8)
    SecItemAdd(add as CFDictionary, nil)
    // Provisional authorization is granted without a prompt, so nothing waits on a tap.
    let center = UNUserNotificationCenter.current()
    _ = try? await center.requestAuthorization(options: [.alert, .provisional])
    let content = UNMutableNotificationContent()
    content.title = key
    let trigger = UNTimeIntervalNotificationTrigger(timeInterval: 86_400, repeats: false)
    try? await center.add(UNNotificationRequest(identifier: key, content: content, trigger: trigger))
}

private func report() async {
    let center = UNUserNotificationCenter.current()
    let settings = await center.notificationSettings()
    let pending = await center.pendingNotificationRequests()
    let present = [
        "preference": UserDefaults.standard.bool(forKey: key),
        "group_preference": UserDefaults(suiteName: group)?.bool(forKey: key) ?? false,
        "keychain": SecItemCopyMatching(keychainItem as CFDictionary, nil) == errSecSuccess,
        "notification_authorization": settings.authorizationStatus != .notDetermined,
        "pending_notifications": !pending.isEmpty,
    ]
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("report.json")
    try? JSONEncoder().encode(present).write(to: url, options: .atomic)
}

@main
struct ResetFixtureApp: App {
    var body: some Scene {
        WindowGroup {
            Text("Reset fixture")
                .task {
                    if CommandLine.arguments.contains("seed") {
                        await seed()
                    }
                    await report()
                }
        }
    }
}
