import XCTest

final class Flow: XCTestCase {
  @MainActor func capture(_ name: String) {
    let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
    attachment.name = name
    attachment.lifetime = .keepAlways
    add(attachment)
  }
  @MainActor func testSample() throws {
    let app = XCUIApplication()
    app.launch()
    let sample = app.buttons["sample"]
    guard sample.waitForExistence(timeout: 20) else {
      capture("launch")
      XCTFail("No sample")
      return
    }
    capture("home")
    sample.tap()
    let button = app.buttons["generate"]
    guard button.waitForExistence(timeout: 6) else {
      capture("editor-error")
      XCTFail("No generation action")
      return
    }
    capture("editor")
    button.tap()
    let confirm = app.buttons["确认体验"]
    guard confirm.waitForExistence(timeout: 5) else {
      capture("confirmation")
      XCTFail("Demo required")
      return
    }
    confirm.tap()
    let first = app.buttons.matching(identifier: "result").firstMatch
    guard first.waitForExistence(timeout: 25) else {
      capture("jobs")
      XCTFail("No result")
      return
    }
    first.tap()
    let save = app.buttons["保存到相册"]
    XCTAssertTrue(save.waitForExistence(timeout: 8))
    XCTAssertTrue(save.wait(for: \.isEnabled, toEqual: true, timeout: 12))
    capture("work")
  }
}
