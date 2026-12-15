"""deploy/aws/deploy-role.yaml의 구조를 확인한다(AWS에 요청하지 않는다).

    python -m unittest discover -s deploy/tests -p "test_cfn_template.py"

CloudFormation 짧은 태그(!Ref, !Sub, !GetAtt)는 PyYAML이 모르므로 태그를 값으로 바꿔 읽는다.
cfn-lint가 없는 환경에서 YAML 파싱과 핵심 보안 속성만 본다. cfn-lint는 CI에 없고 설치하지 않았다.
"""

import re
import unittest
from pathlib import Path

import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "aws" / "deploy-role.yaml"


class Loader(yaml.SafeLoader):
    pass


def tagged(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node)
    else:
        value = loader.construct_mapping(node)
    return {suffix: value}


Loader.add_multi_constructor("!", tagged)


def load():
    return yaml.load(TEMPLATE.read_text(encoding="utf-8"), Loader=Loader)


class DeployRoleTemplateTest(unittest.TestCase):
    def setUp(self):
        self.template = load()
        self.resources = self.template["Resources"]
        self.role = self.resources["DeployRole"]["Properties"]

    def test_the_only_resource_is_the_deploy_role(self):
        # 버킷, 수명 주기 규칙, 인스턴스 역할 권한, OIDC provider는 이 템플릿에 없다(ERP 스택 몫).
        self.assertEqual({name: item["Type"] for name, item in self.resources.items()}, {"DeployRole": "AWS::IAM::Role"})

    def test_it_references_the_existing_oidc_provider_through_a_parameter(self):
        statement = self.role["AssumeRolePolicyDocument"]["Statement"][0]
        self.assertEqual(statement["Principal"]["Federated"], {"Ref": "GitHubOidcProviderArn"})
        self.assertEqual(statement["Action"], "sts:AssumeRoleWithWebIdentity")

    def test_the_trust_compares_aud_and_sub_exactly_on_the_main_branch(self):
        condition = self.role["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
        self.assertEqual(list(condition), ["StringEquals"])
        values = condition["StringEquals"]
        self.assertEqual(values["token.actions.githubusercontent.com:aud"], "sts.amazonaws.com")
        self.assertEqual(values["token.actions.githubusercontent.com:sub"], {"Sub": "${GitHubOidcSubjectPrefix}:ref:refs/heads/main"})

    def test_it_only_sends_run_shell_script_commands_to_the_given_instance(self):
        statements = {item["Sid"]: item for item in self.role["Policies"][0]["PolicyDocument"]["Statement"]}
        send = statements["SendCommandToTheInstance"]
        self.assertEqual(send["Action"], "ssm:SendCommand")
        resources = [item["Sub"] for item in send["Resource"]]
        self.assertTrue(any(r.endswith("instance/${InstanceId}") for r in resources))
        self.assertTrue(any(r.endswith("document/AWS-RunShellScript") for r in resources))
        self.assertEqual(len(resources), 2)
        self.assertEqual(statements["ReadCommandResult"]["Action"], "ssm:GetCommandInvocation")
        self.assertEqual(len(statements), 2)

    def test_the_only_output_is_the_deploy_role_arn_with_an_english_description(self):
        self.assertEqual(list(self.template["Outputs"]), ["DeployRoleArn"])
        description = self.template["Outputs"]["DeployRoleArn"]["Description"]
        self.assertTrue(description.isascii())

    def test_parameter_and_template_descriptions_are_english(self):
        self.assertTrue(self.template["Description"].isascii())
        for name, parameter in self.template["Parameters"].items():
            self.assertTrue(parameter["Description"].isascii(), name)

    def test_parameters_have_patterns_and_no_real_values(self):
        for name, parameter in self.template["Parameters"].items():
            self.assertIn("AllowedPattern", parameter, name)
            self.assertNotIn("Default", parameter, name)

    def test_the_attribution_marker_is_present(self):
        self.assertEqual(self.template["Metadata"]["AWSToolsMetrics"]["AWSAgentToolkit"], "aws-cloudformation@3")


class NoRealValuesTest(unittest.TestCase):
    """저장소에 실제 계정 ID, 인스턴스 ID, ARN, IP 주소를 적지 않는다."""

    ROOT = Path(__file__).resolve().parents[2]
    FILES = [
        *sorted((ROOT / "deploy").rglob("*")),
        *sorted((ROOT / ".github" / "workflows").glob("*.yml")),
        ROOT / "compose.prod.yaml",
        ROOT / ".env.example",
    ]
    # 12자리 계정 ID가 든 ARN, 실제 꼴의 인스턴스 ID(i- 뒤 17자리 16진수), IPv4 주소(예약 주소 127.0.0.1, 0.0.0.0, 192.0.2.x 제외)
    PATTERNS = {
        "계정 ID가 든 ARN": re.compile(r"arn:aws[a-z-]*:[a-z0-9-]+:[a-z0-9-]*:\d{12}:"),
        "인스턴스 ID": re.compile(r"\bi-[0-9a-f]{17}\b"),
        "IPv4 주소": re.compile(r"\b(?!127\.0\.0\.1\b|0\.0\.0\.0\b|192\.0\.2\.)(?:\d{1,3}\.){3}\d{1,3}\b"),
    }

    def test_no_committed_file_has_a_real_looking_value(self):
        found = []
        for path in self.FILES:
            if not path.is_file() or path.suffix not in {".sh", ".yaml", ".yml", ".py", ".example", ".md", ""}:
                continue
            if path.name == "test_cfn_template.py":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for label, pattern in self.PATTERNS.items():
                for match in pattern.finditer(text):
                    found.append(f"{path.relative_to(self.ROOT)}: {label} {match.group(0)}")
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
