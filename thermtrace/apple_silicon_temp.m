#import <Foundation/Foundation.h>
#import <IOKit/hidsystem/IOHIDEventSystemClient.h>

typedef struct __IOHIDEvent *IOHIDEventRef;
typedef struct __IOHIDServiceClient *IOHIDServiceClientRef;
typedef double IOHIDFloat;

IOHIDEventSystemClientRef IOHIDEventSystemClientCreate(CFAllocatorRef allocator);
int IOHIDEventSystemClientSetMatching(IOHIDEventSystemClientRef client, CFDictionaryRef match);
CFArrayRef IOHIDEventSystemClientCopyServices(IOHIDEventSystemClientRef client);
IOHIDEventRef IOHIDServiceClientCopyEvent(IOHIDServiceClientRef service, int64_t eventType, int32_t options, int64_t timestamp);
CFStringRef IOHIDServiceClientCopyProperty(IOHIDServiceClientRef service, CFStringRef key);
IOHIDFloat IOHIDEventGetFloatValue(IOHIDEventRef event, int32_t field);

#define IOHIDEventFieldBase(type) (type << 16)
#define kIOHIDEventTypeTemperature 15

static NSDictionary *matching(void) {
    return @{
        @"PrimaryUsagePage": @0xff00,
        @"PrimaryUsage": @5,
    };
}

static double normalizeTemperature(NSString *name, double value) {
    double safe = fabs(value);
    NSRange range = [name rangeOfString:@"tdev"];
    if (range.location != NSNotFound && safe > 130.0) {
        safe /= 256.0;
    }
    return safe;
}

int main(void) {
    @autoreleasepool {
        IOHIDEventSystemClientRef system = IOHIDEventSystemClientCreate(kCFAllocatorDefault);
        if (!system) {
            fprintf(stderr, "failed to create IOHIDEventSystemClient\n");
            return 1;
        }

        IOHIDEventSystemClientSetMatching(system, (__bridge CFDictionaryRef)matching());
        CFArrayRef servicesRef = IOHIDEventSystemClientCopyServices(system);
        NSArray *services = (__bridge_transfer NSArray *)servicesRef;
        if (!services) {
            CFRelease(system);
            return 0;
        }

        for (id service in services) {
            IOHIDServiceClientRef serviceClient = (__bridge IOHIDServiceClientRef)service;
            NSString *name = (__bridge_transfer NSString *)IOHIDServiceClientCopyProperty(serviceClient, CFSTR("Product"));
            if (!name) {
                continue;
            }
            IOHIDEventRef event = IOHIDServiceClientCopyEvent(serviceClient, kIOHIDEventTypeTemperature, 0, 0);
            if (!event) {
                continue;
            }
            double value = IOHIDEventGetFloatValue(event, IOHIDEventFieldBase(kIOHIDEventTypeTemperature));
            CFRelease(event);
            printf("%s:%.4f\n", name.UTF8String, normalizeTemperature(name, value));
        }

        CFRelease(system);
    }
    return 0;
}
