from otree.api import Bot, Submission, SubmissionMustFail, expect

from . import *
from . import (
    _money, _money_exact, _plan_error, _plan_project, _plan_example_spending, _plan_income, _plan_inheritance_age, _plan_params, _plan_scenario_timing,
    _plan_update_fields,
)

# Run with:  otree test CS1 32
# 8 + 2 per extra layout (C.EXTRA_LAYOUTS) participants cover every cell of layout x scenario order once
# (16 with the four extra layouts); the framing of the follow-up (spending / saving) is drawn at random.
#
# The projections stored by the planning tool (formulas) are compared with a plain year-by-year
# calculation, whatever the tool parameters in settings.py are. With the default parameters, the
# entries and results of ToyLifecycleTool.xlsx are used as well.
SHEET_BASE_SPENDING = [27000, 27000, 27000, 27000, 25000, 25000, 25000, 25000]
SHEET_UPDATED_SPENDING = [31000, 31000, 31000, 31000, 27000, 27000, 27000, 27000]  # sheets "Reframed"
SHEET_CHANGES = dict(  # sheets "Natural_1" and "Natural_2"
    present=[30000, 10000, 5000, 5000, 0, 0, 0, 0],
    future=[2500, 2500, 25000, 10000, 5000, 5000, 0, 0],
)
# (depletion age = age in which savings are used up, bequest); the sheet's notes give the age before
SHEET_BASE_RESULT = (94, 27896.49)
SHEET_RESULTS = dict(
    spend=dict(present=(94, 36090.19), future=(94, 29714.64)),
    change=dict(present=(95, 30123.50), future=(95, 29519.85)),
)


def year_by_year(p, spending, inheritance_age=None):
    """Depletion age and bequest calculated one year at a time, without the formulas of the tool."""
    total = p['initial_wealth']
    depletion_age = bequest = None
    for age in range(p['first_age'], p['first_age'] + 1500):
        year = age - p['first_age']
        if year < C.PLAN_YEARS:
            saving = _plan_income(p, age) - spending[year] + (p['inheritance'] if age == inheritance_age else 0)
        else:
            saving = (p['pension'] - spending[-1]) * (1 + p['growth_rate']) ** (age - p['last_age'])
        total = total + saving if year == 0 else total * (1 + p['interest_rate']) + saving
        if total < PLAN_USED_UP_BELOW and depletion_age is None:
            depletion_age = age
        if age == p['bequest_age']:
            bequest = total
        if depletion_age is not None and bequest is not None:
            break
    return depletion_age, bequest


def check_money_format():
    """Thousands are separated by a small space (narrow no-break space), never by a comma."""
    symbol = C.DEFAULT_CURRENCY_SYMBOL
    expect(THOUSANDS_SEPARATOR, '\u202f')
    expect(_money(999), f'{symbol}999')
    expect(_money(1000), f'{symbol}1\u202f000')
    expect(_money(50000), f'{symbol}50\u202f000')
    expect(_money(-1234567.4), f'-{symbol}1\u202f234\u202f567')
    expect(',', 'not in', _money(123456789))
    # amounts entered by the participant show their cents, if any
    expect(_money_exact(27000), f'{symbol}27\u202f000')
    expect(_money_exact(27000.5), f'{symbol}27\u202f000.50')
    expect(_money_exact(-1234.05), f'-{symbol}1\u202f234.05')
    expect(_money_exact(0.004), f'{symbol}0')


def check_depletion_examples(p, base):
    """The age in which savings are used up agrees with the error message and the inheritance note."""
    ages = list(range(p['first_age'], p['last_age'] + 1))
    # spending too much in one plan year: the error and the note name the same age
    for year in [2, C.PLAN_YEARS - 1]:
        spending = list(base)
        spending[year] = p['initial_wealth'] * 2 + p['salary']
        rows, depletion_age, _ = _plan_project(p, spending)
        expect(depletion_age, ages[year])
        expect(f'used up at age {ages[year]}', 'in', _plan_error(p, spending))
    # all savings spent by the last plan year: used up in that year
    rows, _, _ = _plan_project(p, base)
    spending = base[:-1] + [base[-1] + round(rows[-1]['total'])]
    expect(_plan_project(p, spending)[1], p['last_age'])
    # savings used up by the bequest age exactly when no inheritance is left at that age
    for last in range(p['pension'], p['pension'] + 40000, 50):
        _, depletion_age, bequest = _plan_project(p, base[:-1] + [last])
        expect(depletion_age is not None and depletion_age <= p['bequest_age'], bequest < PLAN_USED_UP_BELOW)


class PlayerBot(Bot):
    # sheet_entries: spends part of the inheritance, expects an own inheritance (follow-up questions)
    # spends_less: reduces spending in some years, expects no own inheritance
    cases = ['sheet_entries', 'spends_less']

    def stored(self, field):
        # Read through a fresh self.player: a player object kept across submissions holds outdated values
        return self.player.field_maybe_none(field)

    def check_projection(self, prefix, p, spending, inheritance_age=None):
        depletion_age, bequest = year_by_year(p, spending, inheritance_age)
        expect(self.stored(f'{prefix}_depletion_age'), depletion_age)
        expect(abs(self.stored(f'{prefix}_bequest') - bequest) < 0.011, True)

    def report_warnings(self, page, changes):
        """What the page sends when it warns about a plan that hardly reacts to the scenario
        (showWarning() in partials/plan_tool_scripts.html); the bots do not run that script."""
        unchanged = [0] * C.PLAN_YEARS
        for kind, reported in [
            ('low_total', unchanged[:-1]),  # a year is missing: counted, but not kept as the first attempt
            ('low_total', unchanged),
            ('low_total', changes),  # the first attempt is not overwritten
            ('low_before', changes),  # no longer exists
            ('other', changes),  # no such warning
        ]:
            page.live_method(self.player, dict(type='plan_warning', kind=kind, changes=reported))
        return unchanged

    def play_round(self):
        expect(self.player.layout, 'in', C.LAYOUTS)
        level, tool = self.player.layout in C.LEVEL_LAYOUTS, self.player.layout in C.TOOL_LAYOUTS
        expect((self.player.entry_frame, self.player.tool), ('level' if level else 'change', tool))
        # the extra layouts are variations of natural_2 (change, no tool) without the reminder and/or the graph
        extra = C.EXTRA_LAYOUTS.get(self.player.layout)
        reminder, graph = (extra['reminder'], extra['graph']) if extra else (True, True)
        has_plan = extra.get('plan', True) if extra else True  # False: Plan_Baseline is skipped
        expect(bool(extra) and (level or tool), False)
        expect((self.player.show_reminder, self.player.show_graph), (reminder, graph))
        expect(self.player.has_initial_plan, has_plan)
        expect(self.player.round_order, 'in', C.ROUND_ORDERS)
        p = _plan_params(self.player)
        sheet_parameters = all(p[name] == value for name, value in PLAN_PARAM_DEFAULTS.items())
        check_money_format()

        yield Instructions_WelcomeScreen, dict(prolific_id='A' * 24, browser_first='bot', isLeaving=False)
        yield AttentionCheck3_AI, dict(lines=1)
        yield AttentionCheck4_AI, dict(cafewall=2)
        yield AttentionCheckResult

        # the group without an initial plan is not told that it will make one on the next page
        expect('On the next page, you will plan how much you spend' in self.html, has_plan)
        expect('We will ask you to make decisions about your spending plans for two scenarios.' in self.html, not has_plan)
        expect("This study is all about your personal views" in self.html, True)
        yield Plan_Intro
        base = _plan_example_spending(p)  # also entered by the "Skip for testing" button
        if sheet_parameters:
            expect(base, SHEET_BASE_SPENDING)
        if self.case == 'spends_less':
            base = [base[0] + 0.55] + base[1:]  # cents are allowed
        base_fields = Plan_Baseline.form_fields
        beyond_means = p['initial_wealth'] + p['salary'] + p['pension'] + p['inheritance'] + 1
        if has_plan:
            yield SubmissionMustFail(Plan_Baseline, dict(zip(base_fields[:-1], base)))  # a year is missing
            yield SubmissionMustFail(Plan_Baseline, dict(zip(base_fields, [-1] + base[1:])))
            # (a comma would be read as a decimal point here: 27,000 as 27.0. The page blocks commas before it
            # submits, see AmountInput in partials/amount_input.html; the bots do not run that script.)
            yield SubmissionMustFail(Plan_Baseline, dict(zip(base_fields, [round(base[0]) + 0.555] + base[1:])))  # 3 decimals
            yield SubmissionMustFail(Plan_Baseline, dict(zip(base_fields, [beyond_means] + base[1:])))  # savings used up
            yield Plan_Baseline, dict(zip(base_fields, base))
            for field, amount in zip(base_fields, base):
                expect(self.stored(field), amount)
            self.check_projection('base', p, base)
            check_depletion_examples(p, base)
            if sheet_parameters and self.case == 'sheet_entries':  # (spends_less has cents in the plan)
                expect((self.stored('base_depletion_age'), self.stored('base_bequest')), SHEET_BASE_RESULT)
        else:
            # no initial plan: Plan_Intro is followed by the first scenario, and nothing of a plan is stored
            expect('Scenario 1 (of 2)' in self.html, True)
            expect('right after you have made your' in self.html, False)
            for field in base_fields + ['base_depletion_age', 'base_bequest']:
                expect(self.stored(field), None)

        entered = 'spend' if level else 'change'
        update_pages = [(Plan_Scenario_1, Plan_Update_1), (Plan_Scenario_2, Plan_Update_2)]
        for scenario_number, (scenario_page, update_page) in enumerate(update_pages, start=1):
            timing = _plan_scenario_timing(self.player, scenario_number)
            inheritance_age = _plan_inheritance_age(p, timing)
            fields = _plan_update_fields(self.player, scenario_number)
            expect(fields[0], f'{timing}_{entered}_y1')
            inheritance_today = 'passed away last night' in self.html

            # the page submits through its own button, which the HTML check does not recognise
            yield Submission(scenario_page, {f'{timing}_scenario_warning': 0}, check_html=False)
            expect(inheritance_today, timing == 'present')

            # comprehension test: wrong timing and amount first, then the correct answers
            comp_page = Plan_Comprehension_1 if scenario_number == 1 else Plan_Comprehension_2
            correct = {f'{timing}_comp_q1_timing': 1 if timing == 'present' else 2,
                       f'{timing}_comp_q2_amount': 3, f'{timing}_comp_q3_reason': 2}
            expect('Reminder about the scenario', 'not in', self.html)
            yield SubmissionMustFail(comp_page, {**correct, f'{timing}_comp_q1_timing': 3, f'{timing}_comp_q2_amount': 1})
            expect('Reminder about the scenario', 'in', self.html)
            yield comp_page, correct
            expect(self.stored(f'{timing}_comp_failed_attempts'), 1)
            expect(self.stored(f'{timing}_comp_wrong_history'), '1,2')
            for field, answer in correct.items():
                expect(self.stored(field), answer)

            # without the tool: only the initial spending as a reminder, no savings and no info box
            expect('Total savings' in self.html, tool)
            expect('Reminder: Initial Financial Plan' in self.html, not tool and reminder)
            expect('in your initial plan' in self.html, has_plan)  # (the note about positive and negative amounts)
            expect('id="plan-notes"' in self.html, tool)  # the info box
            expect('id="plan-chart"' in self.html, graph)
            expect('graph updates as you type' in self.html or 'graph update as you type' in self.html, graph)

            from_sheet = sheet_parameters and self.case == 'sheet_entries'
            if from_sheet and entered == 'spend':
                spending = SHEET_UPDATED_SPENDING
            elif from_sheet:
                spending = [base_year + change for base_year, change in zip(base, SHEET_CHANGES[timing])]
            elif self.case == 'sheet_entries':
                extra = min(p['inheritance'], p['initial_wealth'])
                shares = [0.3, 0.2, 0.1, 0.1, 0, 0, 0, 0]
                spending = [base_year + round(share * extra) for base_year, share in zip(base, shares)]
            else:
                spending = [round(base[0] * 0.9617, 2)] + base[1:-1] + [round(base[-1] * 0.9617, 2)]  # with cents
            changes = [round(spend - base_year, 2) for spend, base_year in zip(spending, base)]

            if entered == 'spend':
                entries = spending
                infeasible = [beyond_means] + entries[1:]  # savings used up
            else:
                entries = changes
                infeasible = [-base[0] - 1] + entries[1:]  # negative spending
            yield SubmissionMustFail(update_page, dict(zip(fields[:-1], entries)))  # a year is missing
            if has_plan:
                yield SubmissionMustFail(update_page, dict(zip(fields, infeasible)))
            yield SubmissionMustFail(update_page, dict(zip(fields, [entries[0] + 0.005] + entries[1:])))  # 3 decimals

            # spends_less: is warned about a plan without any change, revises it and proceeds
            warned = self.case == 'spends_less'
            first_attempt = self.report_warnings(update_page, changes) if warned else changes
            for t in [1.0, 1.5]:  # keystrokes are still timed
                update_page.live_method(self.player, dict(field=fields[0], t=t))
            yield update_page, dict(zip(fields, entries))

            for year, (spend, change) in enumerate(zip(spending, changes), start=1):
                # without an initial plan, the spending is not known: only the change in spending is stored
                expect(self.stored(f'{timing}_spend_y{year}'), spend if has_plan else None)
                expect(self.stored(f'{timing}_change_y{year}'), change)
                expect(self.stored(f'{timing}_change_y{year}_initial'), first_attempt[year - 1])
            expect(self.stored(f'{timing}_warned_low_total'), 3 if warned else 0)
            expect(fields[0], 'in', self.stored('keylog_timing_tuples'))
            if has_plan:
                self.check_projection(timing, p, spending, inheritance_age)
            else:
                expect((self.stored(f'{timing}_depletion_age'), self.stored(f'{timing}_bequest')), (None, None))
            if from_sheet and has_plan:
                result = (self.stored(f'{timing}_depletion_age'), self.stored(f'{timing}_bequest'))
                expect(result, SHEET_RESULTS[entered][timing])

        yield AttentionCheck1_AI, dict(can='red')
        yield AttentionCheck2_AI, dict(words='test')
        if self.case == 'sheet_entries':
            yield BotScreening, dict(recaptcha_response='bot-token')
            expect(self.stored('recaptcha_verified'), True)
        else:
            # "Skip for testing" button
            yield BotScreening, dict(recaptcha_response=C.TESTING_SKIP_TOKEN)
            expect(self.stored('recaptcha_verified'), False)

        demographics = dict(
            Demographics_Age=40, Demographics_AgeExpectation=85,
            Demographics_Sex=1, Demographics_Children=2, Demographics_Education=3)
        if self.case == 'sheet_entries':
            demographics.update(Demographics_Mother=70, Demographics_MotherInheritance=50000)
            yield Demographics_1, demographics

            saving_frame = self.player.inh_followup_frame == 2
            frame_word = 'saving' if saving_frame else 'spending'
            expect(f'no effect on my current {frame_word}', 'in', self.html)
            expect('save less' in self.html, saving_frame)
            yield Inh_Followup_A, dict(inh_followup_effect=2)
            expect(f'does not affect your current {frame_word}', 'in', self.html)
            yield Inh_Followup_B, dict(inh_followup_thought=2)
            yield Inh_Followup_C, dict(inh_followup_why='I prefer to wait until I receive it.')
            expect('if I saved less in advance' in self.html, saving_frame)  # reasons in the same frame
            expect('if I spent some of it in advance' in self.html, not saving_frame)
            yield Inh_Followup_D, dict(
                inh_followup_reason_i=3, inh_followup_reason_ii=2, inh_followup_reason_iii=2,
                inh_followup_reason_iv=2, inh_followup_reason_v=3, inh_followup_reason_vi=2,
                inh_followup_reason_vii=2, inh_followup_reason_other='')
        else:
            yield Demographics_1, demographics

        yield Feedback, dict(OpenFeedback='')
        expect(f'cc={self.session.config["prolific_completion_code"]}', 'in', self.html)
