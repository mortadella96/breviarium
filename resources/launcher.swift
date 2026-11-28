import AppKit
import Foundation
import ServiceManagement

final class BreviariumLauncher: NSObject, NSApplicationDelegate {
    var process: Process?
    var statusItem: NSStatusItem?
    let root = Bundle.main.bundleURL.resolvingSymlinksInPath().deletingLastPathComponent()

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem?.button?.title = "b."
        statusItem?.button?.toolTip = "breviarium · Appunti dai video"
        let menu = NSMenu()
        menu.addItem(withTitle: "Apri breviarium", action: #selector(openApp), keyEquivalent: "o").target = self
        let login = menu.addItem(withTitle: "Avvia al login", action: #selector(toggleLogin), keyEquivalent: "")
        login.target = self
        if CommandLine.arguments.contains("--enable-login-item") && SMAppService.mainApp.status == .notRegistered {
            try? SMAppService.mainApp.register()
        }
        login.state = SMAppService.mainApp.status == .enabled ? .on : .off
        menu.addItem(NSMenuItem.separator())
        menu.addItem(withTitle: "Esci da breviarium", action: #selector(quitApp), keyEquivalent: "q").target = self
        statusItem?.menu = menu
        let python = root.appendingPathComponent("runtime/venv/bin/python")
        guard FileManager.default.fileExists(atPath: python.path) else {
            let alert = NSAlert()
            alert.messageText = "Prepara prima i componenti locali"
            alert.informativeText = "Apri Installa componenti.command nella cartella dell’app. Poi riapri breviarium."
            alert.runModal()
            NSApp.terminate(nil)
            return
        }
        let server = Process()
        server.executableURL = python
        server.arguments = [root.appendingPathComponent("app.py").path, "--open-browser"]
        server.currentDirectoryURL = root
        server.standardOutput = FileHandle.nullDevice
        server.standardError = FileHandle.nullDevice
        do {
            try server.run()
            process = server
        } catch {
            let alert = NSAlert()
            alert.messageText = "breviarium non si è avviata"
            alert.informativeText = "Prova ad aprire Avvia breviarium.command nella cartella dell’app."
            alert.runModal()
            NSApp.terminate(nil)
        }
    }

    @objc func toggleLogin(_ item: NSMenuItem) {
        let service = SMAppService.mainApp
        do {
            if service.status == .enabled {
                try service.unregister()
            } else if service.status == .requiresApproval {
                SMAppService.openSystemSettingsLoginItems()
            } else {
                try service.register()
                if service.status == .requiresApproval {
                    SMAppService.openSystemSettingsLoginItems()
                }
            }
        } catch {
            SMAppService.openSystemSettingsLoginItems()
        }
        item.state = service.status == .enabled ? .on : .off
    }

    @objc func openApp() {
        NSWorkspace.shared.open(URL(string: "http://127.0.0.1:8765")!)
    }

    @objc func quitApp() {
        NSApp.terminate(nil)
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let server = process, server.isRunning {
            server.terminate()
        }
    }
}

if CommandLine.arguments.contains("--login-item-status") {
    switch SMAppService.mainApp.status {
    case .enabled: print("enabled")
    case .requiresApproval: print("requiresApproval")
    case .notRegistered: print("notRegistered")
    case .notFound: print("notFound")
    @unknown default: print("unknown")
    }
    exit(0)
}

let application = NSApplication.shared
let delegate = BreviariumLauncher()
application.delegate = delegate
application.setActivationPolicy(.accessory)
application.run()
