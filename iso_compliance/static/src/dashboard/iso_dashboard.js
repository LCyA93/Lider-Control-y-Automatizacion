/** @odoo-module **/

import { Component, onWillStart, onMounted, onPatched, onWillUnmount, useState, useRef } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { loadBundle } from "@web/core/assets";
import { _t } from "@web/core/l10n/translation";

export class IsoDashboard extends Component {
    static template = "iso_compliance.IsoDashboard";

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");

        this.trendChartRef = useRef("trendChart");
        this.severityChartRef = useRef("severityChart");
        this._trendChart = null;
        this._severityChart = null;

        this.periodOptions = [
            { value: "1m", label: _t("Last month") },
            { value: "3m", label: _t("Last 3 months") },
            { value: "6m", label: _t("Last 6 months") },
            { value: "12m", label: _t("Last 12 months") },
            { value: "all", label: _t("All time") },
        ];

        this.state = useState({
            loading: true,
            data: null,
            period: "6m",
        });

        onWillStart(async () => {
            await loadBundle("web.chartjs_lib");
            await this._loadData();
        });

        onMounted(() => this._renderCharts());
        onPatched(() => this._renderCharts());
        onWillUnmount(() => this._destroyCharts());
    }

    async _loadData() {
        this.state.loading = true;
        this.state.data = await this.orm.call("iso.ncr", "get_dashboard_data", [], { period: this.state.period });
        this.state.loading = false;
    }

    async refresh() {
        await this._loadData();
    }

    async onPeriodChange(ev) {
        this.state.period = ev.target.value;
        await this._loadData();
    }

    _destroyCharts() {
        if (this._trendChart) {
            this._trendChart.destroy();
            this._trendChart = null;
        }
        if (this._severityChart) {
            this._severityChart.destroy();
            this._severityChart = null;
        }
    }

    _renderCharts() {
        if (this.state.loading || !this.state.data || typeof window.Chart === "undefined") {
            return;
        }
        this._destroyCharts();
        this._renderTrendChart();
        this._renderSeverityChart();
    }

    _renderTrendChart() {
        const canvas = this.trendChartRef.el;
        if (!canvas) {
            return;
        }
        const trend = this.state.data.ncr_trend || [];
        this._trendChart = new window.Chart(canvas, {
            type: "line",
            data: {
                labels: trend.map((r) => r.month),
                datasets: [{
                    label: _t("NCRs raised"),
                    data: trend.map((r) => r.count),
                    borderColor: "#0D9488",
                    backgroundColor: "rgba(13, 148, 136, 0.15)",
                    fill: true,
                    tension: 0.3,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
            },
        });
    }

    _renderSeverityChart() {
        const canvas = this.severityChartRef.el;
        if (!canvas) {
            return;
        }
        const bySeverity = this.state.data.ncr_by_severity || {};
        const labels = ["minor", "major", "critical"];
        const colors = { minor: "#3B82F6", major: "#F59E0B", critical: "#EF4444" };
        this._severityChart = new window.Chart(canvas, {
            type: "doughnut",
            data: {
                labels: labels.map((l) => l[0].toUpperCase() + l.slice(1)),
                datasets: [{
                    data: labels.map((l) => bySeverity[l] || 0),
                    backgroundColor: labels.map((l) => colors[l]),
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
            },
        });
    }

    _openAction(model, name, domain) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: model,
            view_mode: "list,form",
            views: [[false, "list"], [false, "form"]],
            domain: domain || [],
        });
    }

    openNcrs(domain) {
        this._openAction("iso.ncr", _t("Non-Conformances"), domain);
    }

    openCapas(domain) {
        this._openAction("iso.capa", _t("CAPA"), domain);
    }

    openAudits(domain) {
        this._openAction("iso.audit", _t("Audits"), domain);
    }

    openDocuments(domain) {
        this._openAction("iso.document", _t("Documents"), domain);
    }

    openRisks(domain) {
        this._openAction("iso.risk", _t("Risk & Opportunity Register"), domain);
    }

    openObjectives(domain) {
        this._openAction("iso.objective", _t("Quality Objectives"), domain);
    }

    openComplaints(domain) {
        this._openAction("iso.complaint", _t("Customer Complaints"), domain);
    }

    openEquipment(domain) {
        this._openAction("iso.equipment", _t("Equipment & Calibration"), domain);
    }

    openTraining() {
        if (this.state.data.can_see_training_matrix) {
            this.action.doAction("iso_compliance.action_iso_training_status");
        } else {
            this.openMyTraining();
        }
    }

    openMyTraining() {
        this.action.doAction("iso_compliance.action_iso_my_training");
    }

    openReadiness(standard) {
        this.action.doAction("iso_compliance.action_iso_clause_readiness", {
            additionalContext: { [`search_default_${standard}`]: 1, search_default_in_use: 0 },
        });
    }

    openNcrForm(ncrId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name: _t("Non-Conformance Report"),
            res_model: "iso.ncr",
            view_mode: "form",
            views: [[false, "form"]],
            res_id: ncrId,
        });
    }
}

registry.category("actions").add("iso_compliance.dashboard", IsoDashboard);
