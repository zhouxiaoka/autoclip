#import <Foundation/Foundation.h>
#import <Vision/Vision.h>
#import <CoreImage/CoreImage.h>

// Local preview helper. Inputs are generated in a private temporary directory.
int main(int argc, const char **argv) {
    @autoreleasepool {
        CIContext *context = [CIContext contextWithOptions:nil];
        VNGeneratePersonSegmentationRequest *request = [VNGeneratePersonSegmentationRequest new];
        request.qualityLevel = VNGeneratePersonSegmentationRequestQualityLevelBalanced;
        request.outputPixelFormat = kCVPixelFormatType_OneComponent8;
        CGColorSpaceRef gray = CGColorSpaceCreateDeviceGray();
        for (int i=1; i<argc; i++) @autoreleasepool {
            NSURL *url = [NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[i]]];
            VNImageRequestHandler *handler = [[VNImageRequestHandler alloc] initWithURL:url options:@{}];
            if (![handler performRequests:@[request] error:nil] || !request.results.count) return 1;
            CIImage *image = [CIImage imageWithCVPixelBuffer:request.results.firstObject.pixelBuffer];
            if (![context writePNGRepresentationOfImage:image toURL:[url URLByAppendingPathExtension:@"mask.png"]
                  format:kCIFormatL8 colorSpace:gray options:@{} error:nil]) return 2;
        }
        CGColorSpaceRelease(gray);
    }
    return 0;
}
