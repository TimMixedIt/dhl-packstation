"""Check the parcel size input in both overview forms and the single-station card."""


async def check_parcel_size(page, artifact_dir):
    await page.reload()
    await page.evaluate("window.ready")
    await page.set_viewport_size({"width": 420, "height": 1500})
    await page.evaluate("""() => {
        const hass = makeHass();
        hass.user = {id:"mock-admin", is_admin:true};
        window.sizeHass = hass;
        window.lastCall = undefined;
        single.setConfig({type:"custom:dhl-packstation-card",station:"1-67141189",show_size_check:true});
        single.hass = hass;
        multi.setConfig({type:"custom:dhl-packstation-overview-card"});
        multi.hass = hass;
    }""")
    single = page.locator("dhl-packstation-card dhl-packstation-size-check")
    await single.locator("summary").click()
    for name, value in [("Länge", "35"), ("Breite", "25"), ("Höhe", "9,5")]:
        await single.get_by_label(name).fill(value)
    assert await single.get_by_text("Passt ins Fach M.").is_visible()
    assert await single.get_by_text("Hier gerade 4 M-Fächer frei.").is_visible()
    assert not await single.get_by_role("button").count()
    await single.screenshot(path=str(artifact_dir / "size-single.png"))
    await page.evaluate("""() => {
        sizeHass.states["sensor.renamed_189_free_m"].state = "0";
        single.hass = sizeHass;
    }""")
    assert await single.get_by_label("Höhe").evaluate(
        "el => el === el.getRootNode().activeElement"
    )
    assert await single.get_by_text(
        "M ist hier belegt, aber 7 L-Fächer sind frei."
    ).is_visible()

    multi = page.locator("dhl-packstation-overview-card")
    await multi.get_by_role("button", name="Paketalarm").click()
    check = multi.locator("dhl-packstation-size-check")
    await check.locator("summary").click()
    for name, value in [("Länge", "20"), ("Breite", "50"), ("Höhe", "30")]:
        await check.get_by_label(name).fill(value)
    await check.get_by_label("Höhe").press("Enter")
    assert await page.evaluate("window.lastCall") is None
    add = check.get_by_role("button", name="Als L-Paket hinzufügen")
    await add.click()
    await add.click()
    assert await multi.locator('form input[name="l"]').input_value() == "2"
    assert await check.get_by_text("Hinzugefügt. Jetzt 2× L.").is_visible()
    await multi.screenshot(path=str(artifact_dir / "size-alarm.png"))
    await page.evaluate("multi.hass = {...sizeHass}")
    assert await check.get_by_label("Breite").input_value() == "50"
    assert await multi.locator('form input[name="l"]').input_value() == "2"

    await page.evaluate("""() => multi.setConfig({type:"custom:dhl-packstation-overview-card",
        show_package_alarm:false, show_recommendation:true})""")
    local = multi.locator(".local-plan")
    await local.locator("summary").click()
    for name, value in [("Länge", "50"), ("Breite", "30"), ("Höhe", "20")]:
        await local.get_by_label(name, exact=True).fill(value)
    await local.get_by_role("button", name="Als L-Paket hinzufügen").click()
    assert await local.locator('input[name="l"]').input_value() == "1"
