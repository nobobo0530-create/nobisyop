// 写真の主役だけを残して、背景を白にする（macOS の Vision。この Mac の中だけで動く。外へは送らない）
//   whitebg <入力> <出力.jpg> [<入力2> <出力2.jpg> ...]
// 1回で何枚でもできる（2026-12-07。1枚ずつ動かすと毎回の立ち上がりで遅くなるため）。結果は1枚1行で、入れた順に出す：
//   OK 主役 N個 WxH ／ NONE 主役が見つかりません ／ ERROR 理由
import Foundation
import Vision
import CoreImage
import ImageIO
import UniformTypeIdentifiers

let a = CommandLine.arguments
guard a.count >= 3, (a.count - 1) % 2 == 0 else { print("usage: whitebg in out.jpg [in2 out2.jpg ...]"); exit(2) }
let ctx = CIContext()

func one(_ srcPath: String, _ dstPath: String) -> (String, Int32) {
    let src = URL(fileURLWithPath: srcPath), dst = URL(fileURLWithPath: dstPath)
    guard let ci0 = CIImage(contentsOf: src, options: [.applyOrientationProperty: true]) else { return ("ERROR 読めません", 1) }
    guard let cg = ctx.createCGImage(ci0, from: ci0.extent) else { return ("ERROR 変換できません", 1) }
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    let req = VNGenerateForegroundInstanceMaskRequest()
    do { try handler.perform([req]) } catch { return ("ERROR \(error.localizedDescription)", 1) }
    guard let r = req.results?.first else { return ("NONE 主役が見つかりません", 3) }
    let inst = r.allInstances
    do {
        let buf = try r.generateMaskedImage(ofInstances: inst, from: handler, croppedToInstancesExtent: false)
        let fg = CIImage(cvPixelBuffer: buf)
        let white = CIImage(color: CIColor(red: 1, green: 1, blue: 1)).cropped(to: fg.extent)
        let out = fg.composited(over: white)
        guard let ocg = ctx.createCGImage(out, from: fg.extent),
              let d = CGImageDestinationCreateWithURL(dst as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { return ("ERROR 書けません", 1) }
        CGImageDestinationAddImage(d, ocg, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
        CGImageDestinationFinalize(d)
        return ("OK 主役 \(inst.count)個 \(ocg.width)x\(ocg.height)", 0)
    } catch { return ("ERROR \(error.localizedDescription)", 1) }
}

let pairs = (a.count - 1) / 2
var last: Int32 = 0
for i in 0..<pairs {
    let (line, code) = autoreleasepool { one(a[1 + i * 2], a[2 + i * 2]) }
    print(line); fflush(stdout)
    last = code
}
// 1枚だけの時は、前と同じ終わり方（0=できた 3=主役なし 1=失敗）
exit(pairs == 1 ? last : 0)
