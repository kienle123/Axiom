#import <AppKit/AppKit.h>

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        if (argc != 2) return 2;
        NSBitmapImageRep *image = [[NSBitmapImageRep alloc]
            initWithBitmapDataPlanes:NULL pixelsWide:1024 pixelsHigh:1024
            bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
            colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:0];
        [NSGraphicsContext saveGraphicsState];
        [NSGraphicsContext setCurrentContext:[NSGraphicsContext graphicsContextWithBitmapImageRep:image]];
        [[NSColor clearColor] setFill];
        NSRectFill(NSMakeRect(0, 0, 1024, 1024));
        [[NSColor colorWithSRGBRed:0.93 green:0.95 blue:0.90 alpha:1] setFill];
        [[NSBezierPath bezierPathWithRoundedRect:NSMakeRect(32, 32, 960, 960)
                                          xRadius:214 yRadius:214] fill];
        NSColor *ink = [NSColor colorWithSRGBRed:0.20 green:0.37 blue:0.29 alpha:1];
        [ink setStroke];
        NSBezierPath *links = [NSBezierPath bezierPath];
        links.lineWidth = 40;
        links.lineJoinStyle = NSLineJoinStyleRound;
        [links moveToPoint:NSMakePoint(512, 672)];
        [links lineToPoint:NSMakePoint(512, 512)];
        [links moveToPoint:NSMakePoint(280, 352)];
        [links lineToPoint:NSMakePoint(280, 512)];
        [links lineToPoint:NSMakePoint(744, 512)];
        [links lineToPoint:NSMakePoint(744, 352)];
        [links stroke];
        NSRect boxes[] = {NSMakeRect(424, 672, 176, 176),
                          NSMakeRect(192, 176, 176, 176),
                          NSMakeRect(656, 176, 176, 176)};
        for (int i = 0; i < 3; i++) {
            NSBezierPath *box = [NSBezierPath bezierPathWithRoundedRect:boxes[i] xRadius:28 yRadius:28];
            [[NSColor colorWithSRGBRed:0.89 green:0.93 blue:0.85 alpha:1] setFill];
            [box fill];
            [ink setStroke];
            box.lineWidth = 32;
            [box stroke];
        }
        [NSGraphicsContext restoreGraphicsState];
        NSData *png = [image representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        NSError *error = nil;
        BOOL saved = [png writeToFile:[NSString stringWithUTF8String:argv[1]] options:NSDataWritingAtomic error:&error];
        if (!saved) { fprintf(stderr, "%s\n", error.localizedDescription.UTF8String); return 1; }
    }
    return 0;
}
