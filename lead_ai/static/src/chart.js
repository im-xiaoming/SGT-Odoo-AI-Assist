import { Component, t, useProps } from "@odoo/owl";
import { useChart } from "@web/core/utils/chart_hook";

const COLORS = ["#714B67", "#21b799", "#e4a900", "#5b8def"];

/** Draws one chart spec from the agent: {type, title, labels, datasets: [{label, data}]}. */
export class LeadAIChart extends Component {
    static template = "lead_ai.Chart";
    props = useProps({ chart: t.object() });

    canvas = useChart(() => {
        const c = this.props.chart;
        return {
            type: c.type,
            data: {
                labels: [...c.labels],
                // Copy: Chart.js mutates datasets, which must not touch the reactive state.
                datasets: c.datasets.map((d, i) => ({
                    label: d.label,
                    data: [...d.data],
                    borderColor: COLORS[i % COLORS.length],
                    backgroundColor: COLORS[i % COLORS.length],
                })),
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { title: { display: true, text: c.title } },
            },
        };
    });
}
