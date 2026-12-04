import io
import json
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from .schema import AREAS
from .service import usage


MONEY = {
    'total_funds', 'funds_released', 'spent', 'released', 'balance', 'committed',
    'food_required_cost', 'food_cost', 'bedding_cost', 'medicine_cost',
    'transport_cost', 'cost',
}
LABELS = {
    'camp': 'Camp ID',
    'women_children': 'Women and children',
    'women_children_capacity': 'Women and children capacity',
    'price': 'Price (PKR/kg)',
    'total_funds': 'Funds committed',
    'funds_released': 'Funds released',
    'spent': 'Planned spend',
    'released': 'Released to date',
    'balance': 'Balance to date',
    'food_required_cost': 'Full ration demand cost',
    'food_cost': 'Planned ration cost',
    'doctor_availability': 'Doctor coverage',
    'prompt_tokens': 'Input tokens',
    'completion_tokens': 'Output tokens',
    'duration_seconds': 'Duration (seconds)',
}
AREA_TABLES = {
    'shelter': (
        ('Camp occupancy', 'camp name families people capacity remaining_capacity'),
        ('Separate accommodation', 'camp women_children women_children_capacity other_people separate_section'),
    ),
    'food': (
        ('Daily ration allocation', 'day camp families demand_kg allocated_kg shortfall_kg price cost'),
    ),
    'transport': (
        ('Trip manifest', 'day vehicle trip camp cargo load_kg capacity_kg cost'),
        ('Route and vehicle details', 'day vehicle trip type route generator cold_box'),
        ('Trip timing', 'day vehicle trip start_time end_time availability_start availability_end'),
    ),
    'medical': (
        ('Medical supplies', 'day camp people packs cost powered_cold_chain_required'),
        ('Clinical coverage', 'day camp doctor doctor_start doctor_end doctor_availability'),
    ),
    'budget': (
        ('Donor fund breakdown', 'day fund area committed released spent balance allowed_areas'),
    ),
    'shifts': (
        ('Staffing schedule', 'day camp shift start end required staff shortfall volunteers'),
        ('Clinical coverage by shift', 'day camp shift doctor_start doctor_end doctor_availability'),
    ),
}
BUDGET_TOTALS = (
    'total_funds', 'funds_released', 'spent', 'food_required_cost', 'food_cost',
    'bedding_cost', 'medicine_cost', 'transport_cost',
)


def report(snapshot):
    calls = [call for run in snapshot['runs'] for call in run['calls']]
    return {
        **snapshot,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'total_usage': usage(calls),
    }


def label(key):
    return LABELS.get(key, key.replace('_', ' ').capitalize())


def value_text(value):
    if value is None:
        return 'Unknown'
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, dict):
        return ', '.join(f'{label(key)}: {value_text(item)}' for key, item in value.items()) or 'None recorded'
    if isinstance(value, list):
        separator = '\n' if any(isinstance(item, (dict, list)) for item in value) else ', '
        return separator.join(value_text(item) for item in value) or 'None recorded'
    return str(value)


def plan_value(key, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if key in MONEY or key == 'price':
            return f'{value:,.2f}'
        return f'{value:,}'
    return value_text(value)


def record_lines(value, name=None, depth=0, *, decode_fields=(), decode_value=False, compact=False):
    indent = '  ' * depth
    prefix = f'{indent}{name}:' if name else indent
    if decode_value and isinstance(value, str) and value.lstrip().startswith(('{', '[')):
        try:
            value = json.loads(value)
        except (ValueError, RecursionError):
            pass
    if isinstance(value, (dict, list)) and value:
        if name:
            yield prefix
        child_depth = depth + (name is not None)
        if isinstance(value, dict):
            entries = ((label(key), item, key in decode_fields) for key, item in value.items())
        else:
            entries = ((f'Item {index}', item, False) for index, item in enumerate(value, 1))
        pending = ''
        for child, item, decode in entries:
            if compact and isinstance(value, dict) and not decode and not isinstance(item, (dict, list)):
                field = f'{child}: {value_text(item)}'
                if '\n' not in field and len(field) <= 90:
                    if pending and len(pending) + len(field) + 3 > 100:
                        yield '  ' * child_depth + pending
                        pending = ''
                    pending = f'{pending} | {field}' if pending else field
                    continue
            if pending:
                yield '  ' * child_depth + pending
                pending = ''
            yield from record_lines(
                item, child, child_depth, decode_fields=decode_fields, decode_value=decode, compact=compact,
            )
        if pending:
            yield '  ' * child_depth + pending
    else:
        display = value_text(value)
        if '\n' in display:
            if name:
                yield prefix
            yield from (indent + ('  ' if name else '') + line for line in display.split('\n'))
        else:
            yield f'{prefix} {display}' if name else indent + display


def plan_table(layout, rows, columns):
    headers = [
        'Camp name' if key == 'name' else label(key) + (' (PKR)' if key in MONEY else '')
        for key in columns
    ]
    layout.table(headers, [[plan_value(key, row.get(key)) for key in columns] for row in rows])


def render_report(data, layout):
    plan = data.get('plan') or {}
    summary = plan.get('summary', {})
    areas = plan.get('areas', {})
    layout.heading('ReliefOps AI | Operation and audit report', 0)
    layout.lines([
        'Exported at ' + data['generated_at'],
        'Plan status: ' + plan.get('status', 'not generated').replace('_', ' '),
        'Plan version: ' + value_text(plan.get('version')),
        'Plan generated at: ' + value_text(plan.get('generated_at')),
        'Operation dates: ' + (', '.join(plan.get('days', [])) or 'Unknown'),
        'Planner: ' + value_text(plan.get('solver')),
    ])
    layout.heading('Executive summary', 1)
    layout.table(['Measure', 'Planned value'], [
        (label(key) + (' (PKR)' if key in MONEY else ''), plan_value(key, value))
        for key, value in summary.items()
    ])

    for area in AREAS:
        layout.heading(area.title(), 1)
        if area == 'food':
            layout.lines([
                'Ration demand uses the family allocation and daily ration rate. Planned cost uses '
                'allocated kilograms at the price effective on each day. Shortfall is demand minus allocation.'
            ])
        if area == 'budget':
            layout.heading('Funding and cost totals (PKR)', 2)
            layout.table(['Measure', 'Amount'], [
                (label(key), plan_value(key, summary[key])) for key in BUDGET_TOTALS if key in summary
            ])
            layout.lines([
                'Planned spend is the amount assigned to donor funds. Released amounts and balances '
                'are cumulative per fund and date. Repeated fund and date balances should be counted once.'
            ])
        rows = areas.get(area, [])
        if not rows:
            layout.lines(['No plan rows recorded.'])
            continue
        for title, fields in AREA_TABLES[area]:
            layout.heading(title, 2)
            plan_table(layout, rows, fields.split())
        if area == 'shifts' and areas.get('volunteer_hours'):
            layout.heading('Daily volunteer hours', 2)
            plan_table(layout, areas['volunteer_hours'], ['day', 'volunteer', 'hours'])

    for title, records in (
        ('Validation and unmet requirements', plan.get('issues', [])),
        ('Constraint checks', plan.get('constraint_results', [])),
        ('Planning decisions', plan.get('decisions', [])),
        ('Changes from previous plan', data.get('changes', [])),
    ):
        layout.heading(title, 1)
        layout.records(records)

    layout.heading('Messages and source decisions', 1)
    messages = data.get('messages', [])
    if not messages:
        layout.lines(['No messages recorded.'])
    for message in messages:
        layout.heading(f'Message {message["id"]}', 2)
        layout.records(
            {key: value for key, value in message.items() if key != 'id'},
            decode_fields=('reason',),
        )

    layout.heading('Original inputs', 1)
    layout.records(data.get('inputs', []))

    for title, records in (
        ('Plan source facts', plan.get('facts', [])),
        ('Plan rules', plan.get('rules', [])),
    ):
        if records:
            layout.heading(title, 1)
            layout.records(records)

    layout.heading('Full model trace', 1)
    if not data['runs']:
        layout.lines(['No runs recorded.'])
    for run in data['runs']:
        layout.heading(f'RUN {run["id"]} | {run["type"]} | {run["status"].replace("_", " ")}', 2)
        layout.records({
            key: value for key, value in run.items() if key not in ('id', 'type', 'status', 'calls', 'usage')
        }, decode_fields=('reason',))
        if not run['calls']:
            layout.lines(['No model calls for this run.'])
        for call in run['calls']:
            layout.heading(f'CALL {call["number"]} | {call["model"]} | {call["area"]}', 3)
            for key, value in call.items():
                if key in ('number', 'model', 'area'):
                    continue
                name = 'Provider-reported usage' if key == 'usage' else label(key)
                if key == 'error' and value is None:
                    value = 'None'
                trace_fields = ('content', 'value_json') if key in ('input', 'output') else ()
                layout.records(
                    value, name, decode_fields=trace_fields, decode_value=key == 'output',
                )
        layout.records(run['usage'], 'RUN TOKEN TOTAL')
    layout.records(data['total_usage'], 'OVERALL REPORTED TOKEN TOTAL')


class TextLayout:
    def __init__(self):
        self.content = []

    def heading(self, title, level):
        if self.content:
            self.content.append('')
        self.content.append(title.upper() if level <= 1 else title)
        if level <= 1:
            self.content.append(('=' if level == 0 else '-') * len(title))

    def lines(self, lines):
        self.content.extend(lines)

    def records(self, *args, **kwargs):
        self.lines(record_lines(*args, **kwargs))

    def table(self, headers, rows):
        if not rows:
            self.lines(['No data available.'])
        for number, row in enumerate(rows, 1):
            if len(headers) == 2:
                self.lines(record_lines(row[1], row[0]))
            else:
                if number > 1:
                    self.content.append('')
                self.content.append(f'Record {number}:')
                for header, value in zip(headers, row):
                    self.lines(record_lines(value, header, depth=1))

    def result(self):
        return '\n'.join(self.content) + '\n'


class PdfLayout:
    def __init__(self):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate

        self.buffer = io.BytesIO()
        self.doc = SimpleDocTemplate(
            self.buffer, pagesize=A4, title='ReliefOps AI | Operation and audit report',
            leftMargin=40, rightMargin=40, topMargin=56, bottomMargin=46,
        )
        self.ink = colors.HexColor('#17324A')
        self.teal = colors.HexColor('#08756D')
        self.muted = colors.HexColor('#51677B')
        self.line = colors.HexColor('#CFDDE5')
        self.stripe = colors.HexColor('#F0F6F8')
        self.white = colors.white
        body = ParagraphStyle('ReportBody', fontName='Helvetica', fontSize=9, leading=13, textColor=self.ink)
        self.body = body
        self.cell = ParagraphStyle('ReportCell', parent=body, fontSize=8, leading=10)
        self.cell_header = ParagraphStyle(
            'ReportCellHeader', parent=self.cell, fontName='Helvetica-Bold', textColor=colors.white,
        )
        self.headings = [
            ParagraphStyle(
                f'ReportHeading{level}', parent=body, fontName='Helvetica-Bold', fontSize=size,
                leading=size + 4, spaceBefore=before, spaceAfter=after,
                textColor=self.ink if level == 0 else self.teal,
            )
            for level, (size, before, after) in enumerate(((24, 0, 12), (15, 15, 7), (11, 10, 5), (9, 8, 3)))
        ]
        self.story = []

    def paragraph(self, text, style):
        from reportlab.platypus import Paragraph

        text = text.expandtabs(4)
        indent = min(24, len(text) - len(text.lstrip(' ')))
        markup = '&nbsp;' * indent + escape(text.lstrip(' ')).replace('\n', '<br/>')
        return Paragraph(markup or '&nbsp;', style)

    def heading(self, title, level):
        from reportlab.platypus import CondPageBreak

        self.story.append(CondPageBreak((110, 95, 70, 40)[level]))
        self.story.append(self.paragraph(title, self.headings[level]))

    def lines(self, lines):
        self.story.extend(self.paragraph(line, self.body) for line in lines)

    def records(self, *args, **kwargs):
        self.lines(record_lines(*args, **kwargs, compact=True))

    def table(self, headers, rows):
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.platypus import LongTable, Spacer, TableStyle

        if not rows:
            self.lines(['No data available.'])
            return
        minimums, preferred = [], []
        for index, header in enumerate(headers):
            values = [header, *(row[index] for row in rows)]
            longest_word = max((stringWidth(word, 'Helvetica-Bold', 8) for value in values
                                for word in value.split()), default=0)
            longest_line = max(stringWidth(value, 'Helvetica-Bold', 8) for value in values)
            minimums.append(max(32, min(76, longest_word + 12)))
            preferred.append(max(40, min(130, longest_line + 12)))
        available = self.doc.width - 12
        extra = available - sum(minimums)
        if extra >= 0:
            widths = [minimum + extra * target / sum(preferred) for minimum, target in zip(minimums, preferred)]
        else:
            widths = [available * minimum / sum(minimums) for minimum in minimums]
        cells = [[self.paragraph(header, self.cell_header) for header in headers]]
        cells.extend([self.paragraph(value, self.cell) for value in row] for row in rows)
        table = LongTable(cells, colWidths=widths, repeatRows=1, splitInRow=1, hAlign='LEFT')
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), self.ink),
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [self.white, self.stripe]),
            ('LINEBELOW', (0, 0), (-1, 0), 1.1, self.teal),
            ('LINEBELOW', (0, -1), (-1, -1), 0.5, self.line),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ]))
        self.story.extend([table, Spacer(1, 6)])

    def page_furniture(self, canvas, doc):
        width, height = doc.pagesize
        canvas.setStrokeColor(self.line)
        canvas.line(40, height - 43, width - 40, height - 43)
        canvas.line(40, 37, width - 40, 37)
        canvas.setFont('Helvetica-Bold', 8)
        canvas.setFillColor(self.teal)
        canvas.drawString(40, height - 34, 'RELIEFOPS AI')
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(self.muted)
        canvas.drawRightString(width - 40, height - 34, 'FLOOD RELIEF OPERATIONS')
        canvas.drawString(40, 25, 'Operation and audit report')
        canvas.drawRightString(width - 40, 25, f'Page {doc.page}')

    def result(self):
        self.doc.build(self.story, onFirstPage=self.page_furniture, onLaterPages=self.page_furniture)
        return self.buffer.getvalue()


def render(data, layout):
    render_report(data, layout)
    return layout.result()


def text_report(snapshot):
    return render(report(snapshot), TextLayout())


def pdf_report(snapshot):
    return render(report(snapshot), PdfLayout())


def save_reports(snapshot, directory):
    path = Path(directory)
    path.mkdir(parents=True, exist_ok=True)
    data = report(snapshot)
    version = (data.get('plan') or {}).get('version', 0)
    base = path / f'reliefops-v{version}-run{data["runs"][-1]["id"]}'
    base.with_suffix('.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    base.with_suffix('.txt').write_text(render(data, TextLayout()), encoding='utf-8')
    return base
