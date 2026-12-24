import Foundation
import Sparkle

/// Downloads, checks and installs a new version with Sparkle, without Sparkle's own windows.
///
/// Sparkle only runs after a click: it never checks by itself. `prepareToInstall` stops the server
/// before the app is replaced, and the update is cancelled when it reports that it couldn't.
final class ChavanniUpdater: NSObject, SPUUserDriver {
    struct Callbacks {
        /// What the menu bar shows while the update runs.
        let progress: (String) -> Void
        /// The app must quit now, so that it can be replaced.
        let quit: () -> Void
        /// Stops the server, then says whether the app can be replaced.
        let prepareToInstall: (@escaping (Bool) -> Void) -> Void
        /// The update ended without a restart, with the reason unless the person knows it already.
        let ended: (String?) -> Void
    }

    private let callbacks: Callbacks
    private lazy var updater = SPUUpdater(
        hostBundle: .main,
        applicationBundle: .main,
        userDriver: self,
        delegate: nil
    )
    private var hasStarted = false
    private var problem: String?
    private var expectedBytes: UInt64 = 0
    private var receivedBytes: UInt64 = 0

    init(callbacks: Callbacks) {
        self.callbacks = callbacks
    }

    func updateAndRestart() {
        problem = nil
        if !hasStarted {
            do {
                try updater.start()
                hasStarted = true
            } catch {
                callbacks.ended(error.localizedDescription)
                return
            }
        }
        guard !updater.sessionInProgress else {
            callbacks.ended("The last try is still finishing. Try again in a minute.")
            return
        }
        callbacks.progress("Getting the update…")
        updater.checkForUpdates()
    }

    private func install(_ reply: @escaping (SPUUserUpdateChoice) -> Void) {
        // Skipping cancels the install. Dismissing would replace the app at the next quit.
        callbacks.prepareToInstall { ready in reply(ready ? .install : .skip) }
    }

    // MARK: - SPUUserDriver

    func show(_ request: SPUUpdatePermissionRequest, reply: @escaping (SUUpdatePermissionResponse) -> Void) {
        reply(SUUpdatePermissionResponse(automaticUpdateChecks: false, sendSystemProfile: false))
    }

    func showUserInitiatedUpdateCheck(cancellation: @escaping () -> Void) {}

    func showUpdateFound(
        with appcastItem: SUAppcastItem,
        state: SPUUserUpdateState,
        reply: @escaping (SPUUserUpdateChoice) -> Void
    ) {
        if state.stage == .installing {
            install(reply)
        } else {
            reply(.install)
        }
    }

    func showUpdateReleaseNotes(with downloadData: SPUDownloadData) {}

    func showUpdateReleaseNotesFailedToDownloadWithError(_ error: Error) {}

    func showUpdateNotFoundWithError(_ error: Error, acknowledgement: @escaping () -> Void) {
        // Chavanni's own check found one, so Sparkle's "You're up to date!" would only confuse.
        problem = "The new version can't be downloaded from here yet."
        acknowledgement()
    }

    func showUpdaterError(_ error: Error, acknowledgement: @escaping () -> Void) {
        problem = error.localizedDescription
        acknowledgement()
    }

    func showDownloadInitiated(cancellation: @escaping () -> Void) {
        expectedBytes = 0
        receivedBytes = 0
        callbacks.progress("Downloading the update…")
    }

    func showDownloadDidReceiveExpectedContentLength(_ expectedContentLength: UInt64) {
        expectedBytes = expectedContentLength
    }

    func showDownloadDidReceiveData(ofLength length: UInt64) {
        receivedBytes += length
        guard expectedBytes > 0 else { return }
        let percent = min(100, receivedBytes * 100 / expectedBytes)
        callbacks.progress("Downloading the update… \(percent)%")
    }

    func showDownloadDidStartExtractingUpdate() {
        callbacks.progress("Checking the update…")
    }

    func showExtractionReceivedProgress(_ progress: Double) {}

    func showReady(toInstallAndRelaunch reply: @escaping (SPUUserUpdateChoice) -> Void) {
        install(reply)
    }

    func showInstallingUpdate(
        withApplicationTerminated applicationTerminated: Bool,
        retryTerminatingApplication: @escaping () -> Void
    ) {
        callbacks.progress("Installing the update…")
        if !applicationTerminated {
            callbacks.quit()
        }
    }

    func showUpdateInstalledAndRelaunched(_ relaunched: Bool, acknowledgement: @escaping () -> Void) {
        acknowledgement()
    }

    func dismissUpdateInstallation() {
        // Sparkle calls this whenever an update ends without a restart.
        callbacks.ended(problem)
    }
}
