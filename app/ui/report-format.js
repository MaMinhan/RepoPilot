const reportText = value => String(value ?? '').replace(/[&<>"']/g, char =>
    ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);

const reportFields = {
    summary: '摘要',
    issue_category: '问题分类',
    severity: '严重程度',
    information_sufficiency: '证据充分性',
    possible_causes: '可能原因',
    recommended_actions: '排查建议',
    uncertainties: '不确定事项',
    follow_up_questions: '请补充的信息',
    reply_draft: '回复草稿',
};
const reportValues = {
    issue_category: {bug:'缺陷', feature_request:'功能请求', documentation:'文档问题', question:'待诊断问题', other:'其他'},
    severity: {low:'低', medium:'中', high:'高', critical:'严重', unknown:'未定'},
};

function renderReportSections(report) {
    if (!report) return '';
    return Object.entries(reportFields).map(([key, label]) => {
        const value = reportValues[key]?.[report[key]] ?? report[key];
        if (!value || (Array.isArray(value) && !value.length)) return '';
        const body = Array.isArray(value)
            ? '<ul>' + value.map(item => '<li>' + reportText(item) + '</li>').join('') + '</ul>'
            : '<p>' + reportText(value) + '</p>';
        return '<section class="report-section"><h3>' + label + '</h3>' + body + '</section>';
    }).join('');
}

function renderReportCitations(citations) {
    if (!citations?.length) return '';
    return '<section><h2>证据引文</h2>' + citations.map(citation => {
        const [field, index] = citation.field.split('.');
        const label = (reportFields[field] || field) + (index === undefined ? '' : ' ' + (Number(index) + 1));
        const ref = reportText(citation.evidence_id) + ' · 第 ' + Number(citation.line) + ' 行';
        const external = /^https:\/\//i.test(citation.source_url);
        return '<div class="citation"><strong>' + reportText(label) + '</strong><blockquote>' +
            reportText(citation.quote) + '</blockquote><div class="source">' +
            (external ? '<a href="' + reportText(citation.source_url) + '">' + ref + '</a>' : ref) + '</div></div>';
    }).join('') + '</section>';
}
