// 写真の主役だけを残して、背景を白にする（macOS の Vision。この Mac の中だけで動く。外へは送らない）
//   whitebg <入力> <出力.jpg>
import Foundation
import Vision
import CoreImage
import ImageIO
import UniformTypeIdentifiers

let a = CommandLine.arguments
guard a.count >= 3 else { print("usage: whitebg in out.jpg"); exit(2) }
let src = URL(fileURLWithPath: a[1]), dst = URL(fileURLWithPath: a[2])
guard let ci0 = CIImage(contentsOf: src, options: [.applyOrientationProperty: true]) else { print("ERROR 読めません"); exit(1) }
let ctx = CIContext()
guard let cg = ctx.createCGImage(ci0, from: ci0.extent) else { print("ERROR 変換できません"); exit(1) }
let handler = VNImageRequestHandler(cgImage: cg, options: [:])
let req = VNGenerateForegroundInstanceMaskRequest()
do { try handler.perform([req]) } catch { print("ERROR \(error.localizedDescription)"); exit(1) }
guard let r = req.results?.first else { print("NONE 主役が見つかりません"); exit(3) }
let inst = r.allInstances
do {
    let buf = try r.generateMaskedImage(ofInstances: inst, from: handler, croppedToInstancesExtent: false)
    let fg = CIImage(cvPixelBuffer: buf)
    let white = CIImage(color: CIColor(red: 1, green: 1, blue: 1)).cropped(to: fg.extent)
    let out = fg.composited(over: white)
    guard let ocg = ctx.createCGImage(out, from: fg.extent),
          let d = CGImageDestinationCreateWithURL(dst as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { print("ERROR 書けません"); exit(1) }
    CGImageDestinationAddImage(d, ocg, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
    CGImageDestinationFinalize(d)
    print("OK 主役 \(inst.count)個 \(ocg.width)x\(ocg.height)")
} catch { print("ERROR \(error.localizedDescription)"); exit(1) }
