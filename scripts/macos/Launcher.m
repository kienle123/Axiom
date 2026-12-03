#import <AppKit/AppKit.h>
#import <errno.h>
#import <sys/stat.h>
#import <unistd.h>

@interface AxiomLauncher : NSObject <NSApplicationDelegate>
@end

@implementation AxiomLauncher
- (void)showError:(NSString *)message {
    [NSApp activateIgnoringOtherApps:YES];
    NSAlert *alert = [[NSAlert alloc] init];
    alert.messageText = @"Axiom could not open";
    alert.informativeText = message;
    [alert addButtonWithTitle:@"OK"];
    [alert runModal];
    [NSApp terminate:nil];
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        NSString *control = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Axiom/axiomctl"];
        NSString *parentDir = [control stringByDeletingLastPathComponent];
        struct stat ctlStat;
        if (lstat(control.fileSystemRepresentation, &ctlStat) != 0) {
            NSString *message = errno == ENOENT
                ? @"The Axiom background service is not installed. Install it from the Axiom project, then open this application again."
                : @"The Axiom service controller could not be verified.";
            dispatch_async(dispatch_get_main_queue(), ^{ [self showError:message]; });
            return;
        }
        struct stat dirStat;
        if (lstat(parentDir.fileSystemRepresentation, &dirStat) != 0
            || !S_ISDIR(dirStat.st_mode)
            || dirStat.st_uid != getuid()
            || (dirStat.st_mode & (S_IWGRP | S_IWOTH)) != 0) {
            dispatch_async(dispatch_get_main_queue(), ^{
                [self showError:@"The Axiom service directory failed ownership or permission checks."];
            });
            return;
        }
        if (!S_ISREG(ctlStat.st_mode)
            || ctlStat.st_uid != getuid()
            || (ctlStat.st_mode & S_IXUSR) == 0
            || (ctlStat.st_mode & (S_IWGRP | S_IWOTH)) != 0) {
            dispatch_async(dispatch_get_main_queue(), ^{
                [self showError:@"The Axiom service controller failed security validation."];
            });
            return;
        }
        NSTask *task = [[NSTask alloc] init];
        task.executableURL = [NSURL fileURLWithPath:control];
        task.arguments = @[@"start", @"--with-auth"];
        NSPipe *pipe = [NSPipe pipe];
        task.standardOutput = pipe;
        task.standardError = pipe;
        NSError *error = nil;
        if (![task launchAndReturnError:&error]) {
            NSString *message = error.localizedDescription;
            dispatch_async(dispatch_get_main_queue(), ^{ [self showError:message]; });
            return;
        }
        NSData *data = [pipe.fileHandleForReading readDataToEndOfFile];
        [task waitUntilExit];
        id decoded = task.terminationStatus == 0 ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        NSDictionary *status = [decoded isKindOfClass:[NSDictionary class]] ? decoded : nil;
        NSString *rawUrl = [status[@"launch_url"] isKindOfClass:[NSString class]] ? status[@"launch_url"] : status[@"url"];
        NSURL *url = [rawUrl isKindOfClass:[NSString class]] ? [NSURL URLWithString:rawUrl] : nil;
        BOOL valid = [status[@"healthy"] boolValue] && [url.scheme isEqualToString:@"http"]
            && [url.host isEqualToString:@"127.0.0.1"] && url.port.integerValue > 0
            && url.port.integerValue <= 65535 && !url.user && !url.password && !url.query;
        if (!valid) {
            NSString *detail = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] ?: @"No status response was returned.";
            NSRegularExpression *tokenPattern = [NSRegularExpression regularExpressionWithPattern:@"#axiom_token=[^\\s\"']+" options:0 error:NULL];
            if (tokenPattern) {
                detail = [tokenPattern stringByReplacingMatchesInString:detail options:0 range:NSMakeRange(0, detail.length) withTemplate:@"#axiom_token=[redacted]"];
            }
            NSString *message = [NSString stringWithFormat:@"Check the service logs with:\n\n\"%@\" logs\n\n%@", control, detail];
            dispatch_async(dispatch_get_main_queue(), ^{ [self showError:message]; });
            return;
        }
        dispatch_async(dispatch_get_main_queue(), ^{
            if (![[NSWorkspace sharedWorkspace] openURL:url]) {
                NSURLComponents *displayComponents = [NSURLComponents componentsWithURL:url resolvingAgainstBaseURL:NO];
                displayComponents.fragment = nil;
                displayComponents.query = nil;
                displayComponents.user = nil;
                displayComponents.password = nil;
                NSString *safeUrl = displayComponents.string ?: [NSString stringWithFormat:@"http://127.0.0.1:%@", url.port ?: @""];
                [self showError:[NSString stringWithFormat:@"Open your browser and visit %@", safeUrl]];
            } else {
                [NSApp terminate:nil];
            }
        });
    });
}
@end

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        NSApplication *application = [NSApplication sharedApplication];
        [application setActivationPolicy:NSApplicationActivationPolicyRegular];
        AxiomLauncher *delegate = [[AxiomLauncher alloc] init];
        application.delegate = delegate;
        [application run];
    }
    return 0;
}
