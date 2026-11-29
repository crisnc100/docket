// Prints an RTF file to PDF through AppKit's text system, the path TextEdit uses for
// "Export as PDF". cupsfilter has no RTF filter on macOS, so this is the Quartz route for
// invoices richer than plain text.
import AppKit

let arguments = CommandLine.arguments
guard arguments.count == 3 else {
    FileHandle.standardError.write("usage: rtf2pdf.swift <in.rtf> <out.pdf>\n".data(using: .utf8)!)
    exit(2)
}
let text = try NSAttributedString(
    url: URL(fileURLWithPath: arguments[1]), options: [:], documentAttributes: nil)

let info = NSPrintInfo()
info.paperSize = NSSize(width: 612, height: 792)
info.topMargin = 54
info.bottomMargin = 54
info.leftMargin = 54
info.rightMargin = 54
info.horizontalPagination = .fit
info.verticalPagination = .automatic
info.isVerticallyCentered = false
info.isHorizontallyCentered = false
info.jobDisposition = .save
info.dictionary()[NSPrintInfo.AttributeKey.jobSavingURL] = URL(fileURLWithPath: arguments[2])

let view = NSTextView(frame: NSRect(x: 0, y: 0, width: 612 - 108, height: 100))
view.textContainerInset = .zero
view.textContainer?.lineFragmentPadding = 0
view.textStorage?.setAttributedString(text)
view.sizeToFit()

let operation = NSPrintOperation(view: view, printInfo: info)
operation.showsPrintPanel = false
operation.showsProgressPanel = false
exit(operation.run() ? 0 : 1)
