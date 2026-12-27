"""Browser checks for independently configured planning features and compact cards."""

import json
import os
from datetime import UTC, datetime


async def check_planning(page, artifact_dir):
    """Check planning with the alarm hidden and build both compact card types."""
    await page.set_viewport_size({"width": 390, "height": 1250})
    await page.clock.set_fixed_time(datetime(2026, 11, 13, 14, tzinfo=UTC))
    await page.evaluate("""() => {
        const hass = makeHass();
        const history = [
            {weekday:4,start:16,days:4,samples:[[3,5,0,1,3],[3,0,0,1,1]]},
            {weekday:5,start:12,days:4,samples:[[3,5,0,1,4]]},
            {weekday:5,start:14,days:4,samples:[[3,0,0,1,4]]}
        ];
        window.planningHistoryReads = 0;
        Object.defineProperty(
            hass.states["sensor.renamed_189_free_total"].attributes, "package_availability_history",
            {get(){ planningHistoryReads++; return history; }}
        );
        hass.states["sensor.renamed_189_source_timestamp"].state = "2026-11-13T13:55:00Z";
        hass.states["sensor.renamed_182_source_timestamp"].state = "2026-11-13T13:52:00Z";
        window.planningConfig = {type:"custom:dhl-packstation-overview-card",
            stations:["1-67141189","1-33104182","1-35460101"],
            show_package_alarm:false, show_station_map:false,
            show_availability_heatmap:true, show_best_dropoff_times:true,
            show_recommendation:true, show_split_suggestion:true};
        multi.setConfig(planningConfig);
        multi.hass = hass;
        window.planningHass = hass;
        window.planningEditor = document.createElement('dhl-packstation-card-editor');
        planningEditor.setConfig(planningConfig);
        planningEditor.hass = hass;
        planningEditor.addEventListener('config-changed', e => multi.setConfig(e.detail.config));
        document.querySelector('#editor').replaceChildren(planningEditor);
        for (const [type, additional] of [
            ["dhl-packstation-compact-card", {}],
            ["dhl-packstation-delivery-card", {station:"1-67141189", packages:{m:2}}],
        ]) {
            const card = document.createElement(type);
            card.setConfig({type:"custom:"+type,...additional});
            card.hass = hass;
            document.body.append(card);
        }
    }""")
    multi = page.locator("dhl-packstation-overview-card")
    local = multi.locator('.local-plan input[name="m"]')
    await local.fill("2")
    await local.dispatch_event("change")
    recommendation = multi.locator(".recommendation")
    assert await recommendation.is_visible()
    assert "Reserve 2× M" in await recommendation.inner_text()
    assert "189" in await recommendation.inner_text()
    await page.evaluate("""() => {
        planningHass.states["sensor.renamed_189_source_timestamp"].attributes.operating_status = "out_of_operation";
        planningHass.states["sensor.renamed_189_source_timestamp"].attributes.capacity = 75;
        multi.hass = planningHass;
        document.querySelector("dhl-packstation-delivery-card").hass = planningHass;
    }""")
    assert "182" in await recommendation.inner_text()
    affected = multi.locator(".station").filter(has_text="189 · ALDI-Markt")
    assert await affected.locator(".compare-label").inner_text() == "Außer Betrieb"
    await affected.locator(".station-toggle").click()
    assert await affected.get_by_text("Fächer insgesamt", exact=True).is_visible()
    assert await affected.get_by_text("75", exact=True).is_visible()
    tile = page.locator("dhl-packstation-delivery-card")
    assert await tile.locator(".fit").inner_text() == "Außer Betrieb"
    await page.evaluate("""() => {
        delete planningHass.states["sensor.renamed_189_source_timestamp"].attributes.operating_status;
        multi.hass = planningHass;
        document.querySelector("dhl-packstation-delivery-card").hass = planningHass;
    }""")
    await local.fill("5")
    await local.dispatch_event("change")
    assert not await recommendation.is_visible()
    split = multi.locator(".split-suggestion")
    assert await split.is_visible()
    assert await split.locator(".split-stop").count() == 2
    assert "4 × M" in await split.locator(".split-stop").first.inner_text()
    assert "1 × M" in await split.locator(".split-stop").last.inner_text()
    await split.screenshot(path=str(artifact_dir / "packstation-split.png"))
    await local.fill("2")
    await local.dispatch_event("change")
    await recommendation.screenshot(
        path=str(artifact_dir / "packstation-recommendation.png")
    )
    insights = multi.locator("dhl-packstation-insights")
    heat = insights.locator("#heat")
    assert await page.evaluate("planningHistoryReads") == 0
    await heat.locator("summary").click()
    await heat.get_by_role("table").wait_for(state="visible")
    assert await page.evaluate("planningHistoryReads") > 0
    assert await heat.get_by_text("75%", exact=True).is_visible()
    minimum = heat.locator('input[name="amount"]')
    await minimum.fill("6")
    await minimum.dispatch_event("change")
    assert not await heat.get_by_text("75%", exact=True).is_visible()
    await minimum.fill("2")
    await minimum.dispatch_event("change")
    await heat.screenshot(path=str(artifact_dir / "packstation-heatmap.png"))
    best = insights.locator("#times")
    await best.locator("summary").click()
    await best.get_by_text("Heute · 16–18").wait_for(state="visible")
    assert await best.get_by_text("Morgen · 12–14").is_visible()
    assert await best.get_by_text("2× M").is_visible()
    await best.screenshot(path=str(artifact_dir / "packstation-best-times.png"))
    editor = page.locator("#editor")
    await editor.get_by_role("switch", name="Wochen-Heatmap anzeigen").uncheck()
    assert not await heat.count()
    assert await best.is_visible()
    await editor.get_by_role("switch", name="Beste Abgabezeiten anzeigen").uncheck()
    assert await insights.count() == 0
    await editor.get_by_role("switch", name="Stationsempfehlung anzeigen").uncheck()
    assert await recommendation.count() == 0
    assert await multi.locator('.local-plan input[name="m"]').input_value() == "2"
    await editor.get_by_role(
        "switch", name="Aufteilung auf zwei Stationen vorschlagen"
    ).uncheck()
    assert await multi.locator(".local-plan").count() == 0
    await editor.get_by_role("switch", name="Beste Abgabezeiten anzeigen").check()
    if not await best.evaluate("(element) => element.open"):
        await best.locator("summary").click()
    manual = best.locator('input[name="m"]')
    await manual.fill("2")
    await manual.dispatch_event("change")
    assert await best.get_by_text("Heute · 16–18").is_visible()
    compact = page.locator("dhl-packstation-compact-card")
    tile = page.locator("dhl-packstation-delivery-card")
    stale = compact.locator('details[data-id="1-35460101"]')
    assert await stale.get_by_text("–", exact=True).count() == 4
    first = compact.locator('details[data-id="1-67141189"]')
    await first.locator("summary").click()
    await page.evaluate("""() => {
        planningHass.states["sensor.renamed_189_free_m"].state = "3";
        document.querySelector("dhl-packstation-compact-card").hass = planningHass;
    }""")
    assert await first.evaluate("(element) => element.open")
    assert "3" in await first.locator("summary").inner_text()
    assert await tile.locator(".fit").is_visible()
    await compact.screenshot(path=str(artifact_dir / "packstation-compact.png"))
    await tile.screenshot(path=str(artifact_dir / "packstation-delivery-tile.png"))
    if axe_path := os.environ.get("AXE_CORE_PATH"):
        await page.add_script_tag(path=axe_path)
        violations = await page.evaluate("""async () =>
            (await axe.run(document, {runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}}))
                .violations.map(v=>({id:v.id, nodes:v.nodes.map(n=>n.target)}))""")
        assert not violations, json.dumps(violations)


async def check_alarm_submit(page):
    """Keep the request in flight across HA updates and repeated submits."""
    await page.evaluate("""() => {
        const hass = makeHass();
        window.alarmSubmitCount = 0;
        hass.callService = () => {
            alarmSubmitCount++;
            return new Promise(resolve => { window.completeAlarmSubmit = resolve; });
        };
        multi.hass = hass;
        window.submitTestHass = hass;
    }""")
    tools = page.locator("dhl-packstation-overview-card dhl-packstation-tools")
    await tools.get_by_role("button", name="Paketalarm").click()
    form = tools.locator("form")
    await form.get_by_label("M", exact=True).fill("1")
    button = form.locator('button[type="submit"]')
    await button.click()
    assert await page.evaluate("alarmSubmitCount") == 1
    await page.evaluate("""() => {
        multi.hass = {
            ...submitTestHass,
            services: {notify: {...submitTestHass.services.notify, mobile_app_new_target: {}}},
        };
    }""")
    assert await button.is_disabled()
    await form.evaluate(
        "form => form.dispatchEvent(new SubmitEvent('submit', {bubbles:true,cancelable:true}))"
    )
    assert await page.evaluate("alarmSubmitCount") == 1
    await page.evaluate("completeAlarmSubmit()")
    assert await button.is_enabled()
