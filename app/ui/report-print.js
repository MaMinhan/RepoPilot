(async () => {
    const button = document.querySelector('#savePdf');
    const status = document.querySelector('#printStatus');
    const id = new URLSearchParams(location.search).get('run');
    try {
        if (!id) throw Error('缺少任务编号');
        const response = await fetch('/api/v1/workbench/' + encodeURIComponent(id));
        if (!response.ok) throw Error('无法读取该任务');
        const task = await response.json();
        if (task.review_required && task.review?.decision !== 'approve') {
            throw Error('报告尚未通过人工审核');
        }
        const report = task.result?.report || task.original;
        if (!report) throw Error('尚未生成报告');
        const states = {unchanged:'初审通过', revised:'复核通过', needs_review:'仍需复核'};
        status.textContent = (task.result ? states[task.result.status] : '原始报告 · 尚待核验') + ' · ' + id;
        document.querySelector('#printReport').innerHTML =
            renderReportSections(report) + renderReportCitations(report.citations);
        button.disabled = false;
        button.onclick = () => window.print();
    } catch (error) {
        status.textContent = error.message;
    }
})();
