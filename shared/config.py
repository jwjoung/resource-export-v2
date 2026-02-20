"""
설정 관리 모듈

환경 변수 및 설정값을 관리합니다.
"""

import os
from dataclasses import dataclass


@dataclass
class Settings:
    """애플리케이션 설정"""
    
    # Slack
    SLACK_SIGNING_SECRET: str = os.environ.get('SLACK_SIGNING_SECRET', '')
    SLACK_BOT_TOKEN: str = os.environ.get('SLACK_BOT_TOKEN', '')
    
    # Fitcloud API
    FITCLOUD_API_URL: str = os.environ.get('FITCLOUD_API_URL', '')
    FITCLOUD_API_KEY: str = os.environ.get('FITCLOUD_API_KEY', '')
    
    # Lambda
    PROCESSOR_LAMBDA_NAME: str = os.environ.get('PROCESSOR_LAMBDA_NAME', '')
    
    # Cross Account STS Lambda
    CROSS_ACCOUNT_STS_LAMBDA_ARN: str = os.environ.get(
        'CROSS_ACCOUNT_STS_LAMBDA_ARN', 
        'arn:aws:lambda:ap-northeast-2:896282668103:function:crossaccount-sts-api'
    )
    
    # Parameter Store Keys - Cross Account User (User 타입 1단계, Role 타입 1단계)
    CROSS_ACCOUNT_USER_ACCESS_KEY_PARAM: str = os.environ.get(
        'CROSS_ACCOUNT_USER_ACCESS_KEY_PARAM',
        '/access-key/crossaccount'
    )
    CROSS_ACCOUNT_USER_SECRET_KEY_PARAM: str = os.environ.get(
        'CROSS_ACCOUNT_USER_SECRET_KEY_PARAM',
        '/secret-key/crossaccount'
    )
    
    # Parameter Store Keys - Cross Account Role (Role 타입 2단계)
    CROSS_ACCOUNT_ROLE_ARN_PARAM: str = os.environ.get(
        'CROSS_ACCOUNT_ROLE_ARN_PARAM',
        '/crossaccountRoleBridge/bridgeRoleName'
    )
    CROSS_ACCOUNT_ROLE_EXTERNAL_ID_PARAM: str = os.environ.get(
        'CROSS_ACCOUNT_ROLE_EXTERNAL_ID_PARAM',
        '/crossaccountRoleBridge/bridgeExternalId'
    )
    
    # AWS 기본 리전
    AWS_DEFAULT_REGION: str = os.environ.get('AWS_DEFAULT_REGION', 'ap-northeast-2')
    
    # 환경
    ENVIRONMENT: str = os.environ.get('ENVIRONMENT', 'dev')
    LOG_LEVEL: str = os.environ.get('LOG_LEVEL', 'INFO')


# 싱글톤 설정 인스턴스
settings = Settings()
