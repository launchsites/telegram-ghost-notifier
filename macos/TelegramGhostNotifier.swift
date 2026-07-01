import AppKit
import Darwin
import Foundation
import UserNotifications

private let defaultPort: UInt16 = 47654
private let loginAgentLabel = "com.telegram-ghost-notifier.app"

private struct NotificationPayload: Decodable {
    let title: String
    let subtitle: String
    let body: String
    let openURL: String

    enum CodingKeys: String, CodingKey {
        case title
        case subtitle
        case body
        case openURL = "open_url"
    }
}

private final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, UNUserNotificationCenterDelegate {
    private var statusItem: NSStatusItem?
    private var connectionItem: NSMenuItem?
    private var telegramItem: NSMenuItem?
    private var notificationsItem: NSMenuItem?
    private var lastNotificationItem: NSMenuItem?
    private var openAtLoginItem: NSMenuItem?

    private var serverSocket: Int32 = -1
    private var listenerProcess: Process?
    private var listenerOutputHandle: FileHandle?
    private var listenerErrorHandle: FileHandle?
    private var lastNotificationDate: Date?

    private let port: UInt16

    override init() {
        if let rawPort = ProcessInfo.processInfo.environment["TELEGRAM_NATIVE_NOTIFIER_PORT"],
           let parsedPort = UInt16(rawPort) {
            port = parsedPort
        } else {
            port = defaultPort
        }
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        configureMenu()

        let center = UNUserNotificationCenter.current()
        center.delegate = self
        requestNotificationPermissionIfNeeded()

        startServer()
        startListener()
        refreshMenuState()
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopListener()
        if serverSocket >= 0 {
            close(serverSocket)
        }
    }

    private func configureMenu() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem = item

        if let button = item.button {
            if let icon = NSImage(named: "MenuBarIcon") ?? NSImage(named: "AppIcon") ?? NSApp.applicationIconImage {
                icon.size = NSSize(width: 18, height: 18)
                icon.isTemplate = true
                button.image = icon
            }
            button.toolTip = "Telegram Ghost Notifier"
        }

        let menu = NSMenu()
        menu.delegate = self

        let titleItem = NSMenuItem(title: "Telegram Ghost Notifier", action: nil, keyEquivalent: "")
        titleItem.isEnabled = false
        menu.addItem(titleItem)
        menu.addItem(NSMenuItem.separator())

        connectionItem = statusMenuItem("Connected: Checking")
        telegramItem = statusMenuItem("Telegram: Checking")
        notificationsItem = statusMenuItem("Notifications: Checking")
        lastNotificationItem = statusMenuItem("Last Notification: Never")
        menu.addItem(connectionItem!)
        menu.addItem(telegramItem!)
        menu.addItem(notificationsItem!)
        menu.addItem(lastNotificationItem!)

        menu.addItem(NSMenuItem.separator())
        openAtLoginItem = makeMenuItem(title: "Open at Login", action: #selector(toggleOpenAtLogin))
        menu.addItem(openAtLoginItem!)
        menu.addItem(makeMenuItem(title: "Quit", action: #selector(quit), keyEquivalent: "q"))

        statusItem?.menu = menu
    }

    private func statusMenuItem(_ title: String) -> NSMenuItem {
        let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        item.isEnabled = false
        return item
    }

    private func makeMenuItem(title: String, action: Selector, keyEquivalent: String = "") -> NSMenuItem {
        let item = NSMenuItem(title: title, action: action, keyEquivalent: keyEquivalent)
        item.target = self
        return item
    }

    func menuWillOpen(_ menu: NSMenu) {
        refreshMenuState()
    }

    private func refreshMenuState() {
        updateConnectionStatus()
        updateTelegramStatus()
        updateLastNotificationStatus()
        updateOpenAtLoginStatus()
        refreshNotificationStatus()
    }

    private func updateConnectionStatus() {
        if let process = listenerProcess, process.isRunning {
            connectionItem?.title = "Connected"
        } else {
            connectionItem?.title = "Disconnected"
        }
    }

    private func updateTelegramStatus() {
        telegramItem?.title = isTelegramRunning() ? "Telegram: Open" : "Telegram: Closed"
    }

    private func updateLastNotificationStatus() {
        guard let lastNotificationDate else {
            lastNotificationItem?.title = "Last Notification: Never"
            return
        }

        let formatter = DateFormatter()
        formatter.dateStyle = .none
        formatter.timeStyle = .short
        lastNotificationItem?.title = "Last Notification: \(formatter.string(from: lastNotificationDate))"
    }

    private func refreshNotificationStatus() {
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            DispatchQueue.main.async {
                let enabled = (
                    settings.authorizationStatus == .authorized ||
                    settings.authorizationStatus == .provisional
                ) && settings.alertSetting == .enabled
                self.notificationsItem?.title = enabled ? "Notifications: Enabled" : "Notifications: Disabled"
            }
        }
    }

    private func requestNotificationPermissionIfNeeded() {
        UNUserNotificationCenter.current().getNotificationSettings { settings in
            guard settings.authorizationStatus == .notDetermined else {
                return
            }
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, error in
                if let error {
                    NSLog("Telegram Ghost Notifier authorization error: \(error.localizedDescription)")
                }
                self.refreshNotificationStatus()
            }
        }
    }

    private func isTelegramRunning() -> Bool {
        let bundleIDs = Set(["ru.keepcoder.Telegram", "org.telegram.desktop"])
        let processNames = Set(["Telegram", "Telegram Desktop"])
        return NSWorkspace.shared.runningApplications.contains { app in
            if let bundleIdentifier = app.bundleIdentifier, bundleIDs.contains(bundleIdentifier) {
                return true
            }
            if let localizedName = app.localizedName, processNames.contains(localizedName) {
                return true
            }
            return false
        }
    }

    @objc private func toggleOpenAtLogin() {
        do {
            if isOpenAtLoginEnabled() {
                try disableOpenAtLogin()
            } else {
                try enableOpenAtLogin()
            }
            updateOpenAtLoginStatus()
        } catch {
            NSLog("Telegram Ghost Notifier login item error: \(error.localizedDescription)")
        }
    }

    private func updateOpenAtLoginStatus() {
        openAtLoginItem?.state = isOpenAtLoginEnabled() ? .on : .off
    }

    private func loginAgentURL() -> URL {
        FileManager.default
            .homeDirectoryForCurrentUser
            .appendingPathComponent("Library/LaunchAgents/\(loginAgentLabel).plist")
    }

    private func isOpenAtLoginEnabled() -> Bool {
        FileManager.default.fileExists(atPath: loginAgentURL().path)
    }

    private func enableOpenAtLogin() throws {
        let launchAgentsURL = loginAgentURL().deletingLastPathComponent()
        try FileManager.default.createDirectory(at: launchAgentsURL, withIntermediateDirectories: true)

        let plist: [String: Any] = [
            "Label": loginAgentLabel,
            "ProgramArguments": ["/usr/bin/open", Bundle.main.bundleURL.path],
            "RunAtLoad": true,
        ]
        let data = try PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0)
        try data.write(to: loginAgentURL(), options: .atomic)
    }

    private func disableOpenAtLogin() throws {
        let url = loginAgentURL()
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
    }

    @objc private func quit() {
        NSApp.terminate(nil)
    }

    private func projectDirectory() -> URL {
        let bundleURL = Bundle.main.bundleURL
        return bundleURL
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
    }

    private func startListener() {
        if let process = listenerProcess, process.isRunning {
            updateConnectionStatus()
            return
        }

        let projectURL = projectDirectory()
        let runScript = projectURL.appendingPathComponent("scripts/run.sh")
        guard FileManager.default.isExecutableFile(atPath: runScript.path) else {
            connectionItem?.title = "Disconnected"
            return
        }

        do {
            let logsURL = projectURL.appendingPathComponent("logs", isDirectory: true)
            try FileManager.default.createDirectory(at: logsURL, withIntermediateDirectories: true)
            let outURL = logsURL.appendingPathComponent("native-listener.out.log")
            let errURL = logsURL.appendingPathComponent("native-listener.err.log")
            FileManager.default.createFile(atPath: outURL.path, contents: nil)
            FileManager.default.createFile(atPath: errURL.path, contents: nil)

            let outputHandle = try FileHandle(forWritingTo: outURL)
            let errorHandle = try FileHandle(forWritingTo: errURL)
            outputHandle.seekToEndOfFile()
            errorHandle.seekToEndOfFile()

            let process = Process()
            process.executableURL = URL(fileURLWithPath: "/bin/bash")
            process.arguments = [runScript.path]
            process.currentDirectoryURL = projectURL
            process.standardOutput = outputHandle
            process.standardError = errorHandle
            process.environment = ProcessInfo.processInfo.environment.merging([
                "TELEGRAM_NOTIFICATION_BACKEND": "native",
                "TELEGRAM_NATIVE_NOTIFIER_PORT": String(port),
            ]) { _, new in new }

            listenerOutputHandle = outputHandle
            listenerErrorHandle = errorHandle
            listenerProcess = process
            process.terminationHandler = { terminatedProcess in
                DispatchQueue.main.async {
                    if self.listenerProcess === terminatedProcess {
                        self.listenerProcess = nil
                        self.listenerOutputHandle = nil
                        self.listenerErrorHandle = nil
                        self.updateConnectionStatus()
                    }
                }
            }

            try process.run()
            updateConnectionStatus()
        } catch {
            connectionItem?.title = "Disconnected"
            NSLog("Telegram Ghost Notifier listener launch error: \(error.localizedDescription)")
        }
    }

    private func stopListener() {
        guard let process = listenerProcess else {
            return
        }

        if process.isRunning {
            process.terminate()
        }

        listenerProcess = nil
        listenerOutputHandle = nil
        listenerErrorHandle = nil
        updateConnectionStatus()
    }

    private func startServer() {
        DispatchQueue.global(qos: .utility).async {
            let socketFD = socket(AF_INET, SOCK_STREAM, 0)
            guard socketFD >= 0 else {
                return
            }

            var reuse: Int32 = 1
            setsockopt(socketFD, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

            var address = sockaddr_in()
            address.sin_family = sa_family_t(AF_INET)
            address.sin_port = in_port_t(self.port).bigEndian
            address.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

            let bindResult = withUnsafePointer(to: &address) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    Darwin.bind(socketFD, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }

            guard bindResult == 0 else {
                close(socketFD)
                return
            }

            guard listen(socketFD, 16) == 0 else {
                close(socketFD)
                return
            }

            self.serverSocket = socketFD

            while true {
                var clientAddress = sockaddr()
                var clientLength = socklen_t(MemoryLayout<sockaddr>.size)
                let clientFD = accept(socketFD, &clientAddress, &clientLength)
                if clientFD >= 0 {
                    DispatchQueue.global(qos: .utility).async {
                        self.handleClient(clientFD)
                    }
                }
            }
        }
    }

    private func handleClient(_ clientFD: Int32) {
        defer { close(clientFD) }

        var bytes = [UInt8](repeating: 0, count: 4096)
        var data = Data()

        while true {
            let count = read(clientFD, &bytes, bytes.count)
            if count <= 0 {
                break
            }

            data.append(bytes, count: count)
            if bytes.prefix(count).contains(10) {
                break
            }
        }

        guard let line = String(data: data, encoding: .utf8)?
            .split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: true)
            .first
        else {
            return
        }

        guard let payloadData = String(line).data(using: .utf8),
              let payload = try? JSONDecoder().decode(NotificationPayload.self, from: payloadData)
        else {
            return
        }

        DispatchQueue.main.async {
            self.postNotification(payload)
        }
    }

    private func postNotification(_ payload: NotificationPayload) {
        let identifier = UUID().uuidString
        let content = UNMutableNotificationContent()
        content.title = payload.subtitle.isEmpty ? payload.title : payload.subtitle
        content.subtitle = ""
        content.body = payload.body
        content.sound = .default
        content.userInfo = [
            "open_url": payload.openURL,
            "notification_id": identifier,
        ]

        let request = UNNotificationRequest(identifier: identifier, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request) { error in
            DispatchQueue.main.async {
                if let error {
                    NSLog("Telegram Ghost Notifier notification error: \(error.localizedDescription)")
                    return
                }
                self.lastNotificationDate = Date()
                self.updateLastNotificationStatus()
            }
        }
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        completionHandler([.banner, .list, .sound])
    }

    func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let request = response.notification.request
        center.removeDeliveredNotifications(withIdentifiers: [request.identifier])

        if let rawURL = request.content.userInfo["open_url"] as? String,
           let url = URL(string: rawURL),
           NSWorkspace.shared.open(url) {
            completionHandler()
            return
        }

        openTelegramFallback()
        completionHandler()
    }

    private func openTelegramFallback() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        process.arguments = ["-a", "Telegram"]
        try? process.run()
    }
}

let app = NSApplication.shared
private let delegate = AppDelegate()
app.delegate = delegate
app.run()
