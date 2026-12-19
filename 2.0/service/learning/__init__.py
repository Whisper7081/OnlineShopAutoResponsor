"""学习/记忆模块：每日总结、话术库、客户档案。

- `learning.store.LearningStore`：本地文件存储（`service/data/learning/`，不进仓库）
- `learning.recorder.LearningRecorder`：写互动流水 + 更新客户档案（脱敏，只存业务要点）
- `learning.playbook.Playbook`：话术库（护栏过滤后直接生效，注入生成提示词）
- `learning.summarizer.DailySummarizer`：每日总结 + 话术提炼
- `learning.job.DailySummaryJob`：每天 `DAILY_SUMMARY_AT` 触发

客户档案的删除由前端/人工决定（不自动按收货时间清理）；后端只提供
`POST /api/learning/profiles/{buyer_id}/received`（标记收货）与 `DELETE`（删除）。
"""

from __future__ import annotations

from learning.job import DailySummaryJob, parse_hhmm, seconds_until
from learning.models import BuyerProfile, DailySummary, PlaybookEntry
from learning.playbook import Playbook
from learning.recorder import LearningRecorder
from learning.store import LearningStore
from learning.summarizer import DailySummarizer, parse_learning_response

__all__ = [
    "BuyerProfile",
    "DailySummarizer",
    "DailySummary",
    "DailySummaryJob",
    "LearningRecorder",
    "LearningStore",
    "Playbook",
    "PlaybookEntry",
    "parse_hhmm",
    "parse_learning_response",
    "seconds_until",
]
