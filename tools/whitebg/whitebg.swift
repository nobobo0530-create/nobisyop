// 写真の主役だけを残して、背景を白にする（macOS の Vision。この Mac の中だけで動く。外へは送らない）
//   whitebg <入力> <出力.jpg> [<入力2> <出力2.jpg> ...]
//   whitebg --nofix ...   色むらの直しをしない（前と同じ、白くするだけ）
//   whitebg --white ...   入力がもう白抜き済みの時（Vision を使わず、白くない所を品物として色むらだけ直す。試し用）
// 1回で何枚でもできる（2026-12-07。1枚ずつ動かすと毎回の立ち上がりで遅くなるため）。結果は1枚1行で、入れた順に出す：
//   OK 主役 N個 WxH 色むら X% ／ NONE 主役が見つかりません ／ ERROR 理由
//
// 色むらの直し（2026-12-14 ユーザー「白抜きはできてるけど、変色(色むら)は修正されてない」「肩あたりの色むらが治ってない」）：
//   照明のせいで、同じ生地なのに肩は黄色っぽく・裾は青白い、のように場所で色がずれる。
//   品物の中の「いちばん多い色の生地」だけを使って、場所ごとの色かぶり（ゆっくり変わる色のずれ）を出し、品物全体の平均の色にそろえる。
//   明るさ・柄・毛並み・汚れは変えない（色の向きだけを、ゆっくり変わる分だけ直す）。別の色の部分（襟の毛皮・ボタン）は、色かぶりを出す時に使わない。
import Foundation
import Vision
import CoreImage
import ImageIO
import UniformTypeIdentifiers

var a = CommandLine.arguments
let noFix = a.contains("--nofix"), already = a.contains("--white")
a = a.filter { $0 != "--nofix" && $0 != "--white" }
guard a.count >= 3, (a.count - 1) % 2 == 0 else { print("usage: whitebg [--nofix] in out.jpg [in2 out2.jpg ...]"); exit(2) }
let ctx = CIContext()

// RGBA8 に描く
func pixels(_ cg: CGImage) -> [UInt8] {
    let w = cg.width, h = cg.height
    var buf = [UInt8](repeating: 0, count: w * h * 4)
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    buf.withUnsafeMutableBytes { p in
        let c = CGContext(data: p.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w * 4, space: cs,
                          bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        c.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
    }
    return buf
}

// 品物の色むらを直して、白の上に置く。rgb は元の写真、m は品物らしさ 0〜1。戻り値は色むらの大きさ（%）
func fixAndComposite(_ rgb: inout [UInt8], _ m: [Float], _ w: Int, _ h: Int, fix: Bool) -> Int {
    var spread = 0
    var gain = [Float](repeating: 1, count: 0), gw = 0, gh = 0, cell = 1
    if fix {
        // 1) 品物全体の平均の色（暗すぎ・白飛びは色が当てにならないので外す）
        var sr = 0.0, sg = 0.0, sb = 0.0
        for i in 0..<(w * h) where m[i] > 0.9 {
            let r = Double(rgb[i*4]), g = Double(rgb[i*4+1]), b = Double(rgb[i*4+2]), l = (r + g + b) / 3
            if l < 35 || l > 250 { continue }
            sr += r / l; sg += g / l; sb += b / l
        }
        let n0 = max(1.0, (sr + sg + sb) / 3)
        let G = [sr / n0, sg / n0, sb / n0]   // いちばん多い色の向き（だいたい）
        // 2) その色に近い所だけで、場所ごとの平均の色を出す（升目）
        cell = max(4, max(w, h) / 96); gw = (w + cell - 1) / cell; gh = (h + cell - 1) / cell
        var cr = [Double](repeating: 0, count: gw * gh), cg = cr, cb = cr, cn = cr
        for y in 0..<h { for x in 0..<w {
            let i = y * w + x
            if m[i] < 0.9 { continue }
            let r = Double(rgb[i*4]), g = Double(rgb[i*4+1]), b = Double(rgb[i*4+2]), l = (r + g + b) / 3
            if l < 35 || l > 250 { continue }
            let d = abs(r / l - G[0]) + abs(g / l - G[1]) + abs(b / l - G[2])
            if d > 0.30 { continue }   // 別の色の部分（襟の毛皮・ボタン・裏地など）は使わない
            let k = (y / cell) * gw + x / cell
            cr[k] += r / l; cg[k] += g / l; cb[k] += b / l; cn[k] += 1
        }}
        // 3) 升目をぼかす（写真の 1/8 ほどの広さ。柄や毛並みは拾わず、照明のゆっくりした色の変化だけ）
        func blur(_ v: inout [Double]) {
            let rad = max(2, gw / 12)
            for _ in 0..<3 {
                var t = v
                for y in 0..<gh { var s = 0.0
                    for x in -rad...(gw - 1 + rad) {
                        if x + rad < gw && x + rad >= 0 { s += v[y * gw + x + rad] }
                        if x - rad - 1 >= 0 && x - rad - 1 < gw { s -= v[y * gw + x - rad - 1] }
                        if x >= 0 && x < gw { t[y * gw + x] = s }
                    } }
                var u = t
                for x in 0..<gw { var s = 0.0
                    for y in -rad...(gh - 1 + rad) {
                        if y + rad < gh && y + rad >= 0 { s += t[(y + rad) * gw + x] }
                        if y - rad - 1 >= 0 && y - rad - 1 < gh { s -= t[(y - rad - 1) * gw + x] }
                        if y >= 0 && y < gh { u[y * gw + x] = s }
                    } }
                v = u
            }
        }
        blur(&cr); blur(&cg); blur(&cb); blur(&cn)
        // 4) 全体の平均（使った所だけ）にそろえる倍率
        var tr = 0.0, tg = 0.0, tb = 0.0, tn = 0.0
        for k in 0..<(gw * gh) where cn[k] > 0 { tr += cr[k]; tg += cg[k]; tb += cb[k]; tn += cn[k] }
        gain = [Float](repeating: 1, count: gw * gh * 3)
        if tn > 0 {
            let T = [tr / tn, tg / tn, tb / tn]
            let maxN = cn.max() ?? 1
            var dev = 0.0
            for k in 0..<(gw * gh) {
                if cn[k] < maxN * 0.02 { continue }   // 近くに生地が無い所は直さない
                let L = [cr[k] / cn[k], cg[k] / cn[k], cb[k] / cn[k]]
                for c in 0..<3 {
                    var f = pow(T[c] / max(0.05, L[c]), 1.0)
                    f = min(1.22, max(0.82, f))
                    gain[k * 3 + c] = Float(f)
                    dev = max(dev, abs(f - 1))
                }
            }
            spread = Int((dev * 100).rounded())
            if dev < 0.015 { gain = [] }   // ほとんどむらが無い時は触らない
        } else { gain = [] }
    }
    // 5) 倍率をなめらかにつないで掛け、白の上に置く
    for y in 0..<h {
        let fy = max(0, min(Float(gh - 1), (Float(y) + 0.5) / Float(cell) - 0.5))
        let y0 = Int(fy), y1 = min(gh - 1, y0 + 1), wy = fy - Float(y0)
        for x in 0..<w {
            let i = y * w + x, al = m[i]
            var r = Float(rgb[i*4]), g = Float(rgb[i*4+1]), b = Float(rgb[i*4+2])
            if !gain.isEmpty && al > 0.01 {
                let fx = max(0, min(Float(gw - 1), (Float(x) + 0.5) / Float(cell) - 0.5))
                let x0 = Int(fx), x1 = min(gw - 1, x0 + 1), wx = fx - Float(x0)
                func gq(_ c: Int) -> Float {
                    let a0 = gain[(y0 * gw + x0) * 3 + c] * (1 - wx) + gain[(y0 * gw + x1) * 3 + c] * wx
                    let a1 = gain[(y1 * gw + x0) * 3 + c] * (1 - wx) + gain[(y1 * gw + x1) * 3 + c] * wx
                    return a0 * (1 - wy) + a1 * wy
                }
                r *= gq(0); g *= gq(1); b *= gq(2)
            }
            rgb[i*4]   = UInt8(max(0, min(255, (r * al + 255 * (1 - al)).rounded())))
            rgb[i*4+1] = UInt8(max(0, min(255, (g * al + 255 * (1 - al)).rounded())))
            rgb[i*4+2] = UInt8(max(0, min(255, (b * al + 255 * (1 - al)).rounded())))
        }
    }
    return gain.isEmpty ? 0 : spread
}

func save(_ rgb: [UInt8], _ w: Int, _ h: Int, _ dst: URL) -> Bool {
    var data = rgb
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    guard let prov = CGDataProvider(data: Data(bytes: &data, count: data.count) as CFData),
          let img = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4, space: cs,
                            bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.noneSkipLast.rawValue), provider: prov,
                            decode: nil, shouldInterpolate: false, intent: .defaultIntent),
          let d = CGImageDestinationCreateWithURL(dst as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { return false }
    CGImageDestinationAddImage(d, img, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
    return CGImageDestinationFinalize(d)
}

func one(_ srcPath: String, _ dstPath: String) -> (String, Int32) {
    let src = URL(fileURLWithPath: srcPath), dst = URL(fileURLWithPath: dstPath)
    guard let ci0 = CIImage(contentsOf: src, options: [.applyOrientationProperty: true]) else { return ("ERROR 読めません", 1) }
    guard let cg = ctx.createCGImage(ci0, from: ci0.extent) else { return ("ERROR 変換できません", 1) }
    let w = cg.width, h = cg.height
    var rgb = pixels(cg)
    var m = [Float](repeating: 0, count: w * h)
    var count = 1
    if already {
        // 白抜き済みの写真：白くない所を品物とみなす（試し用）
        for i in 0..<(w * h) {
            let mn = min(rgb[i*4], rgb[i*4+1], rgb[i*4+2])
            m[i] = mn >= 250 ? 0 : (mn >= 240 ? Float(250 - Int(mn)) / 10 : 1)
        }
    } else {
        let handler = VNImageRequestHandler(cgImage: cg, options: [:])
        let req = VNGenerateForegroundInstanceMaskRequest()
        do { try handler.perform([req]) } catch { return ("ERROR \(error.localizedDescription)", 1) }
        guard let r = req.results?.first else { return ("NONE 主役が見つかりません", 3) }
        let inst = r.allInstances; count = inst.count
        do {
            let mb = try r.generateScaledMaskForImage(forInstances: inst, from: handler)
            // マスクを写真と同じ大きさ・向きの 0〜1 にする
            let mci = CIImage(cvPixelBuffer: mb)
            let sx = CGFloat(w) / mci.extent.width, sy = CGFloat(h) / mci.extent.height
            let mm = mci.transformed(by: CGAffineTransform(scaleX: sx, y: sy))
            guard let mcg = ctx.createCGImage(mm, from: CGRect(x: 0, y: 0, width: w, height: h)) else { return ("ERROR マスクを作れません", 1) }
            let mp = pixels(mcg)
            for i in 0..<(w * h) { m[i] = Float(mp[i*4]) / 255 }
        } catch { return ("ERROR \(error.localizedDescription)", 1) }
    }
    let sp = fixAndComposite(&rgb, m, w, h, fix: !noFix)
    guard save(rgb, w, h, dst) else { return ("ERROR 書けません", 1) }
    return ("OK 主役 \(count)個 \(w)x\(h) 色むら \(sp)%", 0)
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
