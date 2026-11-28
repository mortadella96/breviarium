import AppKit
import Foundation
let destination=URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
try FileManager.default.createDirectory(at:destination,withIntermediateDirectories:true)
for size in [16,32,64,128,256,512,1024] {
 let image=NSImage(size:NSSize(width:size,height:size));image.lockFocus()
 let rect=NSRect(x:0,y:0,width:size,height:size)
 let path=NSBezierPath(roundedRect:rect.insetBy(dx:Double(size)*0.04,dy:Double(size)*0.04),xRadius:Double(size)*0.21,yRadius:Double(size)*0.21)
 NSColor(calibratedRed:0.93,green:0.93,blue:0.93,alpha:1).setFill();path.fill()
 let font=NSFont.systemFont(ofSize:Double(size)*0.59,weight:.semibold)
 let text="b." as NSString
 let attrs:[NSAttributedString.Key:Any]=[.font:font,.foregroundColor:NSColor(calibratedRed:0.08,green:0.08,blue:0.08,alpha:1),.kern:-Double(size)*0.05]
 let bounds=text.size(withAttributes:attrs)
 text.draw(at:NSPoint(x:(Double(size)-bounds.width)/2-Double(size)*0.025,y:(Double(size)-bounds.height)/2),withAttributes:attrs)
 image.unlockFocus()
 let bitmap=NSBitmapImageRep(data:image.tiffRepresentation!)!
 let png=bitmap.representation(using:.png,properties:[:])!
 let names:[String]
 switch size {
 case 16:names=["icon_16x16.png"]
 case 32:names=["icon_16x16@2x.png","icon_32x32.png"]
 case 64:names=["icon_32x32@2x.png"]
 case 128:names=["icon_128x128.png"]
 case 256:names=["icon_128x128@2x.png","icon_256x256.png"]
 case 512:names=["icon_256x256@2x.png","icon_512x512.png"]
 default:names=["icon_512x512@2x.png"]
 }
 for name in names {try png.write(to:destination.appendingPathComponent(name))}
}
