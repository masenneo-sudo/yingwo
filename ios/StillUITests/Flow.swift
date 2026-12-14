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
    if let base = ProcessInfo.processInfo.environment["STILL_TEST_API"] {
      app.launchEnvironment["STILL_API"] = base
    }
    app.launch()
    let sample = app.buttons["sample"]
    guard sample.waitForExistence(timeout: 20) else {
      capture("launch")
      XCTFail("No sample")
      return
    }
    capture("home")
    let mine = app.tabBars.buttons["我的"]
    mine.tap()
    app.buttons.matching(NSPredicate(format: "label CONTAINS %@", "我的形象")).firstMatch.tap()
    XCTAssertTrue(app.buttons["完成"].waitForExistence(timeout: 4))
    capture("profile")
    app.buttons["完成"].tap()
    app.tabBars.buttons["作品"].tap()
    capture("gallery")
    app.tabBars.buttons["创作"].tap()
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
    capture("confirmation")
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
    app.swipeLeft()
    XCTAssertTrue(app.staticTexts["2 / 2"].waitForExistence(timeout: 5))
    capture("second")
  }
}
