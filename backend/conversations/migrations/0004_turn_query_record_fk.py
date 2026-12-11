from django.db import migrations

# Turn(org_id, query_record_id) -> QueryRecord(org_id, id) NO ACTION(ERD 3.1). 채우지 않은 턴(진행 중, 실패)은 검사하지 않는다(MATCH SIMPLE).
# 턴이 지워져도 질의 기록은 남고, 턴이 가리키는 질의 기록은 지울 수 없다.
ADD = (
    "ALTER TABLE conversations_turn ADD CONSTRAINT turn_org_query_record_fk "
    "FOREIGN KEY (org_id, query_record_id) REFERENCES answers_queryrecord (org_id, id)"
)
DROP = "ALTER TABLE conversations_turn DROP CONSTRAINT turn_org_query_record_fk"


class Migration(migrations.Migration):

    dependencies = [
        ("answers", "0001_initial"),
        ("conversations", "0003_turn_blank_lists"),
    ]

    operations = [migrations.RunSQL(sql=ADD, reverse_sql=DROP)]
