import AppKit
import WebKit
import Foundation

guard CommandLine.arguments.count>2,Int32(CommandLine.arguments[2]) != nil else {exit(0)}

let platform=CommandLine.arguments.count>3 ? CommandLine.arguments[3] : "tiktok"
guard ["tiktok","instagram"].contains(platform) else {exit(0)}
let serviceName=platform=="instagram" ? "Instagram" : "TikTok"
let serviceDomain=platform+".com"

final class SocialLogin: NSObject,NSApplicationDelegate,NSWindowDelegate,WKNavigationDelegate,WKUIDelegate {
    var window:NSWindow!
    var web:WKWebView!
    var status:NSTextField!
    var useButton:NSButton!
    let cookieFile=URL(fileURLWithPath:CommandLine.arguments[1])
    let owner=Int32(CommandLine.arguments[2])!

    func applicationDidFinishLaunching(_ notification:Notification) {
        let config=WKWebViewConfiguration()
        config.websiteDataStore=WKWebsiteDataStore.nonPersistent()
        web=WKWebView(frame:.zero,configuration:config)
        web.navigationDelegate=self;web.uiDelegate=self
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:1040,height:790),styleMask:[.titled,.closable,.resizable,.miniaturizable],backing:.buffered,defer:false)
        window.title="breviarium · Accesso \(serviceName)"
        window.delegate=self
        window.minSize=NSSize(width:700,height:550)
        let root=NSView();window.contentView=root
        let explanation=NSTextField(labelWithString:"Accedi a \(serviceName) in questa finestra. Poi scegli “Usa questa sessione”. La sessione resta su questo Mac.")
        explanation.font=NSFont.systemFont(ofSize:12)
        status=NSTextField(labelWithString:"Nessuna password o sessione viene inviata ai modelli di analisi.")
        status.textColor = .secondaryLabelColor;status.font=NSFont.systemFont(ofSize:11)
        useButton=NSButton(title:"Usa questa sessione",target:self,action:#selector(saveSession))
        useButton.bezelStyle = .rounded;useButton.keyEquivalent="\r"
        let cancel=NSButton(title:"Annulla",target:self,action:#selector(cancelLogin));cancel.bezelStyle = .rounded
        for view in [explanation,web!,status!,cancel,useButton!] as [NSView] {view.translatesAutoresizingMaskIntoConstraints=false;root.addSubview(view)}
        NSLayoutConstraint.activate([
            explanation.leadingAnchor.constraint(equalTo:root.leadingAnchor,constant:18),explanation.topAnchor.constraint(equalTo:root.topAnchor,constant:16),
            explanation.trailingAnchor.constraint(lessThanOrEqualTo:root.trailingAnchor,constant:-18),
            web.topAnchor.constraint(equalTo:explanation.bottomAnchor,constant:14),web.leadingAnchor.constraint(equalTo:root.leadingAnchor),web.trailingAnchor.constraint(equalTo:root.trailingAnchor),
            web.bottomAnchor.constraint(equalTo:root.bottomAnchor,constant:-62),
            useButton.trailingAnchor.constraint(equalTo:root.trailingAnchor,constant:-18),useButton.bottomAnchor.constraint(equalTo:root.bottomAnchor,constant:-16),
            cancel.trailingAnchor.constraint(equalTo:useButton.leadingAnchor,constant:-9),cancel.centerYAnchor.constraint(equalTo:useButton.centerYAnchor),
            status.leadingAnchor.constraint(equalTo:root.leadingAnchor,constant:18),status.centerYAnchor.constraint(equalTo:useButton.centerYAnchor),status.trailingAnchor.constraint(lessThanOrEqualTo:cancel.leadingAnchor,constant:-12)
        ])
        window.center();window.makeKeyAndOrderFront(nil);NSApp.activate(ignoringOtherApps:true)
        web.load(URLRequest(url:URL(string:"https://www.\(serviceDomain)/\(platform=="instagram" ? "accounts/login/" : "login")")!))
        Timer.scheduledTimer(withTimeInterval:2,repeats:true) { [weak self] _ in
            guard let self=self else{return}
            if kill(self.owner,0) != 0 || FileManager.default.fileExists(atPath:self.cookieFile.path+".cancel") {NSApp.terminate(nil)}
        }
    }
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        status.stringValue="\(serviceName) non si è caricato. Controlla la connessione e riapri l’accesso dall’app."
    }
    func webView(_ webView:WKWebView,didFail navigation:WKNavigation!,withError error:Error) {
        status.stringValue="La pagina \(serviceName) non è disponibile. Puoi riprovare o importare una sessione dal browser."
    }
    func webView(_ webView:WKWebView,createWebViewWith configuration:WKWebViewConfiguration,
                 for navigationAction:WKNavigationAction,windowFeatures:WKWindowFeatures)->WKWebView? {
        if navigationAction.targetFrame==nil {webView.load(navigationAction.request)}
        return nil
    }
    @objc func saveSession() {
        useButton.isEnabled=false
        web.configuration.websiteDataStore.httpCookieStore.getAllCookies { [weak self] values in
            guard let self=self else{return}
            let cookies=values.filter { cookie in
                let domain=cookie.domain.lowercased().trimmingCharacters(in:CharacterSet(charactersIn:"."))
                return domain==serviceDomain || domain.hasSuffix("."+serviceDomain)
            }
            let loggedIn=cookies.contains { (platform=="instagram" ? ["sessionid"] : ["sessionid","sessionid_ss","sid_tt"]).contains($0.name) && !$0.value.isEmpty }
            guard loggedIn else {
                self.status.stringValue="Completa prima l’accesso a \(serviceName), poi riprova."
                self.useButton.isEnabled=true
                return
            }
            var lines=["# Netscape HTTP Cookie File"]
            for cookie in cookies {
                let values=[(cookie.isHTTPOnly ? "#HttpOnly_" : "")+cookie.domain,
                    cookie.domain.hasPrefix(".") ? "TRUE" : "FALSE",cookie.path,cookie.isSecure ? "TRUE" : "FALSE",
                    String(Int(cookie.expiresDate?.timeIntervalSince1970 ?? 0)),cookie.name,cookie.value]
                if values.contains(where:{$0.contains("\t") || $0.contains("\n") || $0.contains("\r")}) {continue}
                lines.append(values.joined(separator:"\t"))
            }
            do {
                try FileManager.default.createDirectory(at:self.cookieFile.deletingLastPathComponent(),withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
                let data=(lines.joined(separator:"\n")+"\n").data(using:.utf8)!
                try data.write(to:self.cookieFile,options:.atomic)
                try FileManager.default.setAttributes([.posixPermissions:0o600],ofItemAtPath:self.cookieFile.path)
                NSApp.terminate(nil)
            } catch {
                self.status.stringValue="Sessione non salvata. Controlla i permessi della cartella dell’app."
                self.useButton.isEnabled=true
            }
        }
    }
    @objc func cancelLogin(){NSApp.terminate(nil)}
    func windowWillClose(_ notification:Notification){NSApp.terminate(nil)}
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{return true}
}
let app=NSApplication.shared
app.setActivationPolicy(.regular)
let delegate=SocialLogin();app.delegate=delegate
app.run()
