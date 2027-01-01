# Generate native tests from a scenario

The `bajutsu codegen` command turns a scenario into a native test file. The target is XCUITest, Playwright, or UI Automator ([`EMIT_TARGETS`](../../bajutsu/codegen/emit.py)). The test runs in your own CI with no Bajutsu runtime, driver, or model. The transform is structural and deterministic.

## Generate a test

1. Pick the target that names the app. The `--emit` format decides what the target must declare.
2. Run the command ([`codegen`](../../bajutsu/codegen/cli.py)). It writes the source to `--out`, or to stdout without it.

```bash
bajutsu codegen demos/web/scenarios/smoke.yaml --target web \
  --config demos/web/demo.config.yaml --emit playwright --out smoke.spec.ts
```

3. Add the file to the native project, and run it with that project's own runner.

| `--emit` | Suggested file name | The target must declare |
|---|---|---|
| `xcuitest` (default) | `<Name>UITests.swift` | Nothing beyond the target. The launch environment comes from `subject.launch.env` |
| `playwright` | `<stem>.spec.ts` | `subject.url`, the base URL for the test |
| `uiautomator` | `<Name>UITest.kt` | `subject.id`, the Android package |

The file names and required fields come from [`generate_test`](../../bajutsu/codegen/emit.py).

The command exits 2 for an unknown `--emit` or a missing scenario file. It exits 2 for a target without that field too ([`cli.py`](../../bajutsu/codegen/cli.py)). [cli](../reference/generated/cli.md#bajutsu-codegen) lists every option.

## Output

Each scenario becomes one test. XCUITest and UI Automator emit a method, and Playwright emits a `test(...)` block. The test launches the app and runs `setup` and the steps. The `expect` block follows under an `// expect` comment, then `cleanup` ([`to_playwright`](../../bajutsu/codegen/playwright.py), [`to_xcuitest`](../../bajutsu/codegen/xcuitest.py)). The target's launch environment and its setup and cleanup blocks appear in the test ([`_fold_hooks`](../../bajutsu/codegen/emit.py)).

| Format | Class or group | Test name |
|---|---|---|
| XCUITest | `<Stem>UITests`, from title-cased words with no separators | `test_<scenario_name>` |
| UI Automator | `<Stem>UITest`, built the same way | `test_<scenario_name>` |
| Playwright | `test.describe('<Stem>')`, spaced and title-cased | The scenario name as written |

The stem is the `--out` file name without its last extension ([`cli.py`](../../bajutsu/codegen/cli.py)). On stdout, the stem is the scenario file's stem. So `-o smoke.spec.ts` gives the group `Smoke Spec`. A leading digit gets a `_` prefix. Test names keep letters, digits, and `_`. An empty stem gives the class `Generated<Suffix>`. An empty scenario name gives `test_scenario`. Two names in one file can map to one identifier, such as `login-flow` and `login flow`. The second one gets a `_2` suffix and a third gets `_3`. The class still compiles ([`class_name`, `ident`, `IdentAllocator`](../../bajutsu/codegen/common/_functions.py)).

An excerpt of the Playwright output for `smoke.yaml` on stdout, where the stem is `smoke`:

```ts
test.describe('Smoke', () => {
  test('onboard, log in, and increment the counter', async ({ page }) => {
    await page.goto(BASE_URL);

    await page.getByTestId('onboarding.start').click();
    await page.getByTestId('auth.email').fill('a@b.com');
    await expect(page.getByTestId('home.title')).toBeVisible({ timeout: 5000 });

    // expect
    await expect(page.getByTestId('counter.value')).toHaveValue('2');
  });
});
```

## Step mapping

An id selector maps to an accessibility id on iOS and a resource id on Android. On web it maps to the `data-testid` attribute, which [`driver.idAttributes`](../reference/config.md#driver) can change.

| Step | XCUITest | Playwright | UI Automator |
|---|---|---|---|
| `tap` | `el("x").tap()` | `getByTestId('x').click()` | `act(byId("x")).click()` |
| `doubleTap` | `.doubleTap()` | `.dblclick()` | `// TODO` |
| `longPress` | `.press(forDuration: 1.0)` | `.click({ delay: 1000 })` | `.longClick()` |
| `type` | `.tap()` then `.typeText("hi")` | `.fill('hi')` | `.text = "hi"` |
| `press: Enter` | `app.typeText(XCUIKeyboardKey.return.rawValue)` | `page.keyboard.press('Enter')` | `device.pressKeyCode(KeyEvent.KEYCODE_ENTER)` |
| `swipe` up on | `.swipeUp()` | `page.mouse.wheel` at the element | `.swipe(Direction.UP, 0.75f)` |
| `scroll` to | `// TODO` | `.scrollIntoViewIfNeeded()` | `UiScrollable(...).scrollIntoView(...)` |
| `wait for` | `waitForExistence(timeout: 5.0)` | `toBeVisible({ timeout: 5000 })` | `awaitPresent(byId("x"), 5000L)` |
| `wait until gone` | `waitForNonExistence(timeout: 5.0)` | `toBeHidden({ timeout: 5000 })` | `awaitGone(byId("x"), 5000L)` |
| `sleep` | `Thread.sleep(forTimeInterval: 1)` | `page.waitForTimeout(1000)` | `Thread.sleep(1000)` |
| `relaunch` | `app.terminate()`, `app.launch()` | `page.goto(BASE_URL)` | `launch(extras)` |
| `back` | `el("BackButton").tap()` | `page.goBack()` | `device.pressBack()` |
| `openUrl` | `app.open(URL(...))` on iOS 16.4+ | `// TODO` | `// TODO` |
| `exists` | `XCTAssertTrue(el("x").exists)` | `expect(...).toBeVisible()` | `assertTrue(device.hasObject(...))` |
| `value` equals | `XCTAssertEqual(el("x").value as? String, "2")` | `toHaveValue('2')` | `assertEquals("2", ...contentDescription)` |
| `count` of `idMatches` | `matchingId("row.*").count` | `toHaveCount(3)` | `findObjects(...).size` |

The generators map each step as the table shows ([`xcuitest.py`](../../bajutsu/codegen/xcuitest.py), [`playwright.py`](../../bajutsu/codegen/playwright.py), [`uiautomator.py`](../../bajutsu/codegen/uiautomator.py)). A `label` selector becomes a label match (`byLabel`, `getByText`, `By.text`). An `idMatches` selector becomes a pattern query. On iOS, three selector forms become a labeled `// TODO`. One has `within`. One has a regex `labelMatches`. One has a trait the emitter maps to no query, such as `secureTextField` or `pickerWheel`. The traits `notEnabled` and `selected` map to predicate clauses, so they stay supported. The whole step or assertion becomes that comment. A placeholder would let a negated assertion pass on any app. On web, a selector that no single locator expresses becomes a labeled `// TODO`. One locator would drop a constraint. Three cases qualify. One is more than one addressing field, such as `id` and `label`. Another is a trait that is not a role, such as `notEnabled`. The last is more than one trait, such as `[button, link]`. `label` with one `button` or `link` trait is the exception. It becomes `getByRole` with a name.

## Steps without a mapping

- **A comment.** A step with no faithful native call becomes `// TODO: <step> — <reason>; not generated`. That step does not run ([`common/_functions.py`](../../bajutsu/codegen/common/_functions.py)). Search for `TODO` before you rely on the file. A step or assertion holding a `${secrets.*}` or `${vars.*}` placeholder also becomes a `// TODO`. The runner fills it in at run time, and a generated test cannot.
- **A refusal.** A construct that a run alone can decide stops the command with exit 2. It writes nothing. The message names `bajutsu run` as the faithful path ([`_RUNTIME_ONLY_HINT`](../../bajutsu/codegen/common/_functions.py)).

| Refused | Why |
|---|---|
| `if`, `forEach`, `while` | No runtime to evaluate them |
| `extract` | No runtime variables |
| `when` on a step or cleanup rule, or on a target block that reads the environment or a route | Only a run can decide it ([`_reject_undecidable`](../../bajutsu/codegen/emit.py)) |
| A command added by a `hooks.use` component | It runs on the suite's machine, not in the native test ([`_fold_hooks`](../../bajutsu/codegen/emit.py)) |
| A scenario with `targets:` | One `--target` per file. A multi-target scenario would act on the wrong app ([`cli.py`](../../bajutsu/codegen/cli.py)) |

## References

- [`bajutsu/codegen/`](../../bajutsu/codegen/)
- [`bajutsu/codegen/cli.py`](../../bajutsu/codegen/cli.py)
- [`bajutsu/codegen/emit.py`](../../bajutsu/codegen/emit.py)
- [`xcuitest.py`](../../bajutsu/codegen/xcuitest.py)
- [`playwright.py`](../../bajutsu/codegen/playwright.py)
- [`uiautomator.py`](../../bajutsu/codegen/uiautomator.py)
- [`UiAutomatorPreamble.kt`](../../bajutsu/codegen/templates/UiAutomatorPreamble.kt) (the Kotlin every UI Automator file starts with)
- [`bajutsu/codegen/common/`](../../bajutsu/codegen/common/)
