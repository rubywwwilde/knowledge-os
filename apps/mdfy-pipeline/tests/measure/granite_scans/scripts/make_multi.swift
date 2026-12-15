// Builds the six-page `multi` PDF of SPEC-115 part 8 with a real text layer on its native-text pages.
// usage: swift make_multi.swift <multi.json> <image_dir> <out.pdf>
import Foundation
import CoreGraphics
import CoreText
import ImageIO

let args = CommandLine.arguments
guard args.count == 4 else { fputs("usage: make_multi.swift spec.json image_dir out.pdf\n", stderr); exit(2) }
let spec = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: args[1]))) as! [String: Any]
let pw = spec["pt_width"] as! Double, ph = spec["pt_height"] as! Double
var box = CGRect(x: 0, y: 0, width: pw, height: ph)
let ctx = CGContext(URL(fileURLWithPath: args[3]) as CFURL, mediaBox: &box, nil)!

func loadImage(_ name: String) -> CGImage {
    let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: args[2] + "/" + name) as CFURL, nil)!
    return CGImageSourceCreateImageAtIndex(src, 0, nil)!
}
func drawLines(_ page: [String: Any]) {
    let font = CTFontCreateWithName((page["font"] as! String) as CFString, CGFloat(page["size"] as! Double), nil)
    let attrs: [NSAttributedString.Key: Any] = [NSAttributedString.Key(rawValue: kCTFontAttributeName as String): font,
                                              NSAttributedString.Key(rawValue: kCTForegroundColorAttributeName as String): CGColor(gray: 0.1, alpha: 1)]
    var y = ph - (page["y"] as! Double)
    for line in page["lines"] as! [String] {
        let l = CTLineCreateWithAttributedString(NSAttributedString(string: line, attributes: attrs))
        ctx.textPosition = CGPoint(x: page["x"] as! Double, y: y)
        CTLineDraw(l, ctx)
        y -= page["step"] as! Double
    }
}
for page in spec["pages"] as! [[String: Any]] {
    ctx.beginPDFPage(nil)
    ctx.setFillColor(CGColor(gray: 1, alpha: 1)); ctx.fill(box)
    switch page["type"] as! String {
    case "text": drawLines(page)
    case "mixed":
        drawLines(page)
        let r = CGRect(x: page["ix"] as! Double, y: ph - (page["iy"] as! Double) - (page["ih"] as! Double),
                       width: page["iw"] as! Double, height: page["ih"] as! Double)
        ctx.draw(loadImage(page["image"] as! String), in: r)
    default: ctx.draw(loadImage(page["image"] as! String), in: box)
    }
    ctx.endPDFPage()
}
ctx.closePDF()
